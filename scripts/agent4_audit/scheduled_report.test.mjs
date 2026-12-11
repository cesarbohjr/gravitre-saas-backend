import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,rm,readdir,readFile,symlink,chmod} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {runScheduledReport,retrieveScheduledReport} from './scheduled_report.mjs';
import {REPOSITORY} from './github_evidence.mjs';

const FIRST=Date.parse('2026-12-11T01:00:00Z'), HEAD='a'.repeat(40), TREE='b'.repeat(40);
const moduleUrl=new URL('./scheduled_report.mjs',import.meta.url).href;
const repoPrefix='/repos/'+REPOSITORY;
const tokenFixture='fixture-only-not-a-key';
const manifest={items:[{id:'QA01',requirement:'Synthetic fixture only',acceptance_criteria:['fixture'],source_ref:'fixture-only'}],gates:{QA01:{workflow_ids:['qa-01-core.yml']}}};
const fixture=()=>async(raw,opt)=>{
  const url=new URL(raw);
  if(url.origin!=='https://api.github.com'||!url.pathname.startsWith(repoPrefix)||opt.method!=='GET'||opt.headers.authorization!=='Bearer '+tokenFixture) throw Error('unexpected call');
  if(url.pathname.endsWith('/branches/development')) return {ok:true,json:async()=>({name:'development',commit:{sha:HEAD,commit:{tree:{sha:TREE}}}})};
  if(url.pathname.endsWith('/actions/runs')&&url.searchParams.get('head_sha')===HEAD) return {ok:true,json:async()=>({total_count:0,workflow_runs:[]})};
  if(url.pathname.endsWith('/check-runs')) return {ok:true,json:async()=>({total_count:0,check_runs:[]})};
  throw Error('unexpected GitHub URL');
};
async function withDirectory(t) {
  const directory=await mkdtemp(join(tmpdir(),'report-slots-'));
  t.after(()=>rm(directory,{recursive:true,force:true}));
  return directory;
}
function worker(directory, slot, blockToken=false) {
  const script=`
    import {runScheduledReport} from ${JSON.stringify(moduleUrl)};
    const [directory,s,deny]=process.argv.slice(1);
    const slot=Number(s);
    const manifest=${JSON.stringify(manifest)};
    const repoPrefix=${JSON.stringify(repoPrefix)},HEAD='${HEAD}',TREE='${TREE}',tokenFixture='${tokenFixture}';
    const fetchImpl=(${fixture.toString()})();
    const value=await runScheduledReport({directory,slot,manifest,fetchImpl,clock:()=>new Date(slot+900).toISOString(),
      issueToken:()=>deny==='yes' ? (()=>{throw Error('must not mint on replay')})() : tokenFixture});
    console.log(JSON.stringify(value));`;
  const child=spawnSync(process.execPath,['--input-type=module','-e',script,directory,String(slot),blockToken?'yes':'no'],{encoding:'utf8'});
  assert.equal(child.status,0,child.stderr);
  return JSON.parse(child.stdout);
}
test('three scheduled slots persist across fresh OS processes and replay emits no duplicate',async t=>{
  const directory=await withDirectory(t);
  const opened=[];
  for(let i=0;i<3;i++) {
    const slot=FIRST+i*600000;
    const first=worker(directory,slot);
    assert.equal(first.state,'written');assert.equal(first.replay,false);
    assert.equal(first.development_sha,HEAD);assert.equal(first.development_tree,TREE);
    assert.equal(first.timestamp,new Date(slot+900).toISOString());assert.equal(first.storage,'agent4-private-volume');
    const retrieved=await retrieveScheduledReport({directory,slot,reportId:first.report_id});
    assert.equal(retrieved.report.qa_gates.QA01.actions_state,'not_triggered');
    assert(!JSON.stringify(retrieved).includes(tokenFixture));
    opened.push(first);
  }
  for(const earlier of opened) {
    const replay=worker(directory,earlier.slot,true);
    assert.deepEqual(replay,{...earlier,replay:true});
  }
  assert.equal((await readdir(directory)).length,3);
  assert.equal(new Set(opened.map(x=>x.report_id)).size,3);
  await assert.rejects(retrieveScheduledReport({directory,slot:FIRST,reportId:'wrong'}),/digest mismatch/);
});
test('concurrent slot calls cannot replace the winning report',async t=>{
  const directory=await withDirectory(t);
  const run=i=>runScheduledReport({directory,slot:FIRST,manifest,fetchImpl:fixture(),issueToken:()=>tokenFixture,clock:()=>new Date(FIRST+i).toISOString()});
  const [a,b]=await Promise.all([run(1),run(2)]);
  assert.equal(a.state,'written');assert.equal(b.state,'written');
  assert.equal(a.report_id,b.report_id);assert.equal(a.timestamp,b.timestamp);
  assert.equal([a,b].filter(x=>x.replay).length,1);
  assert.equal((await readdir(directory)).length,1);
});
test('reject nonprivate directory, symlink report, invalid slot, and suppress secret issuance error',async t=>{
  const directory=await withDirectory(t);
  const denied=await runScheduledReport({directory,slot:FIRST,manifest,issueToken:()=>{throw Error(tokenFixture)}});
  assert.deepEqual(denied,{state:'not_written',reason:'token_issuance_unavailable'});
  assert.equal((await readdir(directory)).length,0);
  await assert.rejects(retrieveScheduledReport({directory,slot:FIRST+1}),/invalid audit slot/);
  const r=worker(directory,FIRST);
  const bytes=await readFile(join(directory,'slot-'+FIRST+'.json'),'utf8');
  assert(!bytes.includes(tokenFixture));
  await symlink(join(directory,'slot-'+FIRST+'.json'),join(directory,'slot-'+(FIRST+600000)+'.json'));
  await assert.rejects(retrieveScheduledReport({directory,slot:FIRST+600000}),{code:'ELOOP'});
  await chmod(directory,0o755);
  await assert.rejects(retrieveScheduledReport({directory,slot:FIRST,reportId:r.report_id}),/not a private report directory/);
});
