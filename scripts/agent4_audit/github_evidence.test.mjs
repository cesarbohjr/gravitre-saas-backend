import {test} from 'node:test';
import assert from 'node:assert/strict';
import {collectGitHubEvidence,readDevelopmentBinding,REPOSITORY} from './github_evidence.mjs';
const HEAD='a'.repeat(40), TREE='b'.repeat(40), TOKEN='test-token-not-secret';
const RUNS='/repos/'+REPOSITORY+'/actions/runs';
const CHECKS='/repos/'+REPOSITORY+'/commits/'+HEAD+'/check-runs';
const BRANCH='/repos/'+REPOSITORY+'/branches/development';
const base=(key, rows, total_count=rows.length)=>({total_count,[key]:rows});
const run=(id=1,status='completed',conclusion='success')=>({id,run_attempt:2,workflow_id:17,path:'.github/workflows/qa-01.yml',name:'QA 01',status,conclusion,head_sha:HEAD,html_url:'https://not-allowed.example/unsafe'});
const job=(rid=1)=>({id:9,run_id:rid,head_sha:HEAD,name:'Unit tests',status:'completed',conclusion:'success'});
const artifact=(rid=1)=>({id:3,workflow_run:{id:rid,head_sha:HEAD},name:'test-results',expired:false,size_in_bytes:4,
   digest:'sha256:'+'1'.repeat(64),archive_download_url:'https://not-allowed.example/presigned-token'});
const provider=()=>({id:8,head_sha:HEAD,name:'Preview',app:{slug:'vercel'},status:'completed',conclusion:'success'});
const fixtures=fn=>async(s,o)=>{
  const u=new URL(s);
  assert.equal(u.origin,'https://api.github.com');assert.equal(o.method,'GET');assert.equal(o.redirect,'error');
  assert.equal(o.headers.authorization,'Bearer '+TOKEN);
  const v=fn(u);
  if (v instanceof Error) throw v;
  if (typeof v==='number') return {ok:false,status:v};
  if (v===undefined) throw Error('unexpected fetch '+s);
  return {ok:true,json:async()=>v};
};
const defaults=u=>u.pathname===RUNS ? base('workflow_runs',[]) : u.pathname===CHECKS ? base('check_runs',[]) : undefined;
const collect=(fn=defaults,extra={})=>collectGitHubEvidence({token:TOKEN,developmentSha:HEAD,
  observedAt:'2026-12-11T01:00:00Z',fetchImpl:fixtures(fn),...extra});

test('empty exact SHA is complete, not a pending, missing, or failed HTTP query',async()=>{
  const result=await collect(u=>{
    assert.equal(u.searchParams.has('branch'),false);
    assert.equal(u.searchParams.has('event'),false);
    if(u.pathname===RUNS) assert.equal(u.searchParams.get('head_sha'),HEAD);
    return defaults(u);
  });
  assert.deepEqual(result.actions,{state:'complete',runs:[]});
});
test('pending, failed and successful runs are preserved; details use validated run and attempt identity',async()=>{
  const result=await collect(u=>{
    if(u.pathname===RUNS) return base('workflow_runs',[run(1),run(2,'in_progress',null),run(3,'completed','failure')]);
    if(u.pathname===CHECKS) return base('check_runs',[provider()]);
    const id=Number(u.pathname.match(/\/runs\/(\d+)/)?.[1]);
    if(u.pathname===RUNS+'/'+id+'/attempts/2/jobs') return base('jobs',[job(id)]);
    if(u.pathname===RUNS+'/'+id+'/artifacts') return base('artifacts',[artifact(id)]);
  });
  assert.equal(result.actions.state,'complete');
  assert.deepEqual(result.actions.runs.map(r=>[r.status,r.conclusion]),[['completed','success'],['in_progress',null],['completed','failure']]);
  const first=result.actions.runs[0];
  assert.equal(first.jobs.items[0].run_attempt,2);
  assert.equal(first.artifacts.items[0].run_attempt,undefined);
  assert.equal(first.artifacts.items[0].content_verified,false);
  assert.equal(result.checks.items[0].engineering_qa_evidence,false);
  assert(!JSON.stringify(result).includes('not-allowed.example'));
  assert(!JSON.stringify(result).includes(TOKEN));
});
test('an installation permission error and a malformed response never become no-trigger',async()=>{
  for(const outcome of [403,{workflow_runs:null,total_count:0},new Error('fixture '+TOKEN)]){
    const r=await collect(u=>u.pathname===RUNS ? outcome : defaults(u));
    assert.equal(r.actions.state,'unavailable');
    assert(!JSON.stringify(r).includes(TOKEN));
  }
});
test('foreign/malformed run sources do not drive secondary requests',async()=>{
  const calls=[];
  const r=await collect(u=>{
    calls.push(u.pathname);
    return u.pathname===RUNS ? base('workflow_runs',[{...run(),head_sha:TREE}]) : defaults(u);
  });
  assert.equal(r.actions.state,'unavailable');
  assert.deepEqual(calls.sort(),[CHECKS,RUNS].sort());
});
test('a mismatched detail result leaves that detail unavailable; no fake passed artifacts',async()=>{
  const r=await collect(u=>{
    if(u.pathname===RUNS) return base('workflow_runs',[run()]);
    if(u.pathname.endsWith('/jobs')) return base('jobs',[job(5)]);
    if(u.pathname.endsWith('/artifacts')) return base('artifacts',[artifact(5)]);
    return defaults(u);
  });
  assert.equal(r.actions.runs[0].jobs.state,'unavailable');
  assert.equal(r.actions.runs[0].artifacts.state,'unavailable');
});
test('pagination and detail caps are explicit; complete requires every page',async()=>{
  const fixture=u=>{
    if(u.pathname!==RUNS) return defaults(u);
    const page=+u.searchParams.get('page');
    return base('workflow_runs',page===1 ? Array.from({length:100},(_,i)=>run(i+1)) : [run(101)],101);
  };
  const cap=await collect(fixture,{maxPages:1,maxDetailRuns:0});
  assert.equal(cap.actions.state,'incomplete');
  assert.equal(cap.actions.runs[0].jobs.state,'incomplete');
  assert.equal(cap.actions.runs.length,100);
  const full=await collect(fixture,{maxPages:2,maxDetailRuns:0});
  assert.equal(full.actions.state,'complete');
  assert.equal(full.actions.runs.length,101);
});
test('list changes and duplicates cannot report complete',async()=>{
  for(const second of [base('workflow_runs',[run(1)],101),base('workflow_runs',[],100),base('workflow_runs',[],101)]){
    const r=await collect(u=>u.pathname===RUNS ? (u.searchParams.get('page')==='1'
      ? base('workflow_runs',Array.from({length:100},(_,i)=>run(i+1)),101) : second) : defaults(u),{maxDetailRuns:0});
    assert.equal(r.actions.state,'incomplete');
  }
});
test('binding verifies the exact branch, commit and tree; abbreviated hashes never query',async()=>{
  const binding=await readDevelopmentBinding({token:TOKEN,fetchImpl:fixtures(u=>{
    assert.equal(u.pathname,BRANCH);
    return {name:'development',commit:{sha:HEAD,commit:{tree:{sha:TREE}}}};
  })});
  assert.deepEqual(binding,{state:'complete',repository:REPOSITORY,development_sha:HEAD,tree_sha:TREE});
  assert.equal((await readDevelopmentBinding({token:TOKEN,fetchImpl:fixtures(()=>({name:'main'}))})).state,'unavailable');
  await assert.rejects(collect(defaults,{developmentSha:HEAD.slice(0,7)}),/Exact lowercase/);
});
