import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {runEvidenceAudit} from './run_evidence_audit.mjs';
import {REPOSITORY} from './github_evidence.mjs';
const HEAD='a'.repeat(40), TREE='b'.repeat(40), NEXT='c'.repeat(40), TOKEN='fixture-not-a-secret';
const BRANCH='/repos/'+REPOSITORY+'/branches/development';
const manifest={items:['QA01']};
const observedAt='2026-12-11T01:00:00Z';
const bind=(sha=HEAD,tree=TREE)=>({name:'development',commit:{sha,commit:{tree:{sha:tree}}}});
const no_runs={total_count:0,workflow_runs:[]};
const no_checks={total_count:0,check_runs:[]};
function harness({initial=bind(),final=bind(),actions= no_runs}={}) {
  const calls=[];
  let branchCalls=0;
  const fetchImpl=async(raw,options)=>{
    const url=new URL(raw);
    assert.equal(url.origin,'https://api.github.com');
    assert.equal(options.headers.authorization,'Bearer '+TOKEN);
    assert.equal(options.method,'GET');
    if(url.pathname===BRANCH) {
      const body = ++branchCalls%2===1 ? initial : final;
      calls.push('binding');
      if (!body) return {ok:false,status:403};
      return {ok:true,json:async()=>body};
    }
    if(url.pathname.endsWith('/actions/runs')) {
      assert.equal(url.searchParams.get('head_sha'),HEAD);
      calls.push('actions');
      if(!actions) return {ok:false,status:500};
      return {ok:true,json:async()=>actions};
    }
    assert(url.pathname.endsWith('/check-runs')); calls.push('checks');
    return {ok:true,json:async()=>no_checks};
  };
  const reporter=(m,e)=>{
    assert.equal(m,manifest);
    assert.equal(e.development_sha,HEAD);
    assert.equal(e.development_tree,TREE);
    assert.equal(e.observed_at,observedAt);
    assert(!JSON.stringify(e).includes(TOKEN));
    calls.push('reporter');
    return {m,e};
  };
  const seen=new Map();
  const writeReport=async(report)=>{
    calls.push('writer');
    const body=JSON.stringify(report);
    const digest=createHash('sha256').update(body).digest('hex');
    const created=!seen.has(digest);
    if(created) seen.set(digest,body);
    else assert.equal(seen.get(digest),body);
    return {digest,created};
  };
  return {calls,seen,opts:{token:TOKEN,fetchImpl,observedAt,manifest,reporter,writeReport}};
}
test('exact commit and tree reach reporter only after the second binding',async()=>{
  const {opts,calls,seen}=harness();
  const r=await runEvidenceAudit(opts);
  assert.deepEqual(calls,['binding','actions','checks','binding','reporter','writer']);
  assert.equal(r.state,'written');
  assert.equal(r.development_sha,HEAD);
  assert.equal(r.development_tree,TREE);
  assert.equal(r.actions_state,'complete');
  assert.equal(seen.size,1);
});
test('source drift in SHA or tree prevents reporting and writing',async()=>{
  for(const final of [bind(NEXT),bind(HEAD,NEXT)]) {
    const {opts,calls,seen}=harness({final});
    assert.deepEqual(await runEvidenceAudit(opts),{state:'not_written',reason:'development_binding_changed'});
    assert.deepEqual(calls,['binding','actions','checks','binding']);
    assert.equal(seen.size,0);
  }
});
test('either inaccessible branch read prevents report, unlike unavailable CI',async()=>{
  for(const options of [{initial:null},{final:null}]) {
    const {opts,seen}=harness(options);
    assert.match((await runEvidenceAudit(opts)).reason,/development_binding_unavailable$/);
    assert.equal(seen.size,0);
  }
  const {opts,seen}=harness({actions:null});
  const r=await runEvidenceAudit(opts);
  assert.equal(r.state,'written');
  assert.equal(r.actions_state,'unavailable');
  assert.equal(seen.size,1);
});
test('repeated identical snapshot yields one immutable record with an idempotent writer',async()=>{
  const {opts,seen}=harness();
  const one=await runEvidenceAudit(opts);
  const two=await runEvidenceAudit(opts);
  assert.equal(one.receipt.digest,two.receipt.digest);
  assert.equal(one.receipt.created,true);
  assert.equal(two.receipt.created,false);
  assert.equal(seen.size,1);
});
test('reporter failure suppresses writing; writer failure is an uncertain outcome',async()=>{
  const {opts,calls}=harness();
  const rejected=await runEvidenceAudit({...opts,reporter:()=>{throw Error(TOKEN);}});
  assert.equal(rejected.reason,'reporter_rejected_snapshot');
  assert(!calls.includes('writer'));
  const uncertain=await runEvidenceAudit({...opts,writeReport:async()=>{throw Error(TOKEN);}});
  assert.equal(uncertain.state,'write_unconfirmed');
  assert(!JSON.stringify(rejected).includes(TOKEN));
  assert(!JSON.stringify(uncertain).includes(TOKEN));
});
