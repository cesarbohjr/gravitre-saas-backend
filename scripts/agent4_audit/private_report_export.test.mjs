import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {mkdtemp,rm,readFile,readdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {encodeRailwayReport,decodeRailwayReport,projectRailwayReport} from './private_report_export.mjs';
import {runScheduledReport,retrieveScheduledReport} from './scheduled_report.mjs';
const slot=1796952000000, head='a'.repeat(40), tree='b'.repeat(40), batch='acabde01-abcd-1abc-8abc-abcdef201234';
const secret='unstructured private credential or metadata';
const raw={timestamp:'2026-12-11T01:21:58.228Z',development_sha:head,development_tree:tree,
  manifest_sha256:'c'.repeat(64),actions_inventory:'available',
  items:Array.from({length:120},(_,i)=>({item_id:'DEC-'+String(i).padStart(3,'0'),
    requirement:secret,proposed_status:'Blocked',eligible:true,criteria_available:true})),
  qa_gates:{QA01:{actions_state:'passed',certified:true,note:secret}},
  coverage:{requirements_in_manifest:120,examined:14,verified:10},
  supplemental_actions:{development_sha:head,development_tree:tree,inventory_state:'complete',
    runs:Array.from({length:25},(_,i)=>({id:100+i,head_sha:head,workflow_id:i+1,run_attempt:1,name:secret,
      jobs:{state:'complete',items:Array.from({length:40},(_,j)=>({id:10000+(i*40+j),run_id:100+i,run_attempt:1,
        status:'completed',conclusion:'success',head_sha:head,name:secret}))},
      artifacts:{state:'complete',items:[{id:i+1,head_sha:head,run_id:100+i,expired:false,
        digest:'sha256:'+'d'.repeat(64),url:secret}]}}))}};
const report=projectRailwayReport(raw);
const digest=(r=report)=>createHash('sha256').update(JSON.stringify({slot,report:r})+'\n').digest('hex');
const rows=()=>encodeRailwayReport({slot,report,reportId:digest(),batch});
const options={expectedSlot:slot,expectedReportId:digest(),expectedBatch:batch};
test('real scheduled writer, exact byte retrieval, reverse log transport and restart replay',async()=>{
  const directory=await mkdtemp(join(tmpdir(),'private-audit-report-'));
  try {
    let hits=0;
    const issueToken=async()=>{hits++;return secret;};
    const audit=async({token,reporter,writeReport})=>{
      assert.equal(token,secret);return {state:'written',receipt:await writeReport(reporter(raw))};
    };
    const result=await runScheduledReport({directory,slot,issueToken,audit,reporter:projectRailwayReport});
    assert.equal(result.state,'written');
    assert.equal(result.report_id,digest());
    const reopened=await retrieveScheduledReport({directory,slot,reportId:result.report_id});
    const encoded=encodeRailwayReport({slot,report:reopened.report,reportId:result.report_id,batch});
    const logShape=encoded.map(row=>({attributes:Object.entries(row).map(([key,value])=>({key,value:JSON.stringify(value)}))}));
    assert.deepEqual(decodeRailwayReport(logShape.reverse(),options).report,reopened.report);
    const saved=await readFile(join(directory,'slot-'+slot+'.json'),'utf8');
    assert.equal(saved,JSON.stringify({slot,report})+'\n');
    assert.equal(saved.includes(secret),false);
    const replay=await runScheduledReport({directory,slot,issueToken,audit,reporter:projectRailwayReport});
    assert.equal(replay.replay,true);assert.equal(replay.report_id,result.report_id);
    assert.equal(hits,1);assert.equal((await readdir(directory)).length,1);
  } finally {await rm(directory,{recursive:true,force:true});}
});
test('drops private text and unverifiable status claims',()=>{
  assert.equal(JSON.stringify(report).includes(secret),false);
  assert.equal(report.coverage.verified,0);
  assert.equal(report.qa_gates.QA01.certified,false);
  assert.equal(report.items.length,120);
  assert.equal(report.supplemental_actions.runs[0].jobs.items.length,40);
  assert.throws(()=>encodeRailwayReport({slot,report:raw,reportId:digest(raw),batch}),/safe projection/);
  assert.throws(()=>encodeRailwayReport({slot,report,reportId:'e'.repeat(64),batch}),/digest differs/);
});
test('rejects missing, duplicate, wrong-slot and replayed batches',()=>{
  const complete=rows(); assert.ok(complete.length>3);
  assert.throws(()=>decodeRailwayReport(complete.slice(1),options));
  assert.throws(()=>decodeRailwayReport([complete[0],...complete.slice(0,-1)],options));
  assert.throws(()=>decodeRailwayReport(complete,{...options,expectedSlot:slot+600000}));
  assert.throws(()=>decodeRailwayReport(complete,{...options,expectedBatch:'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}));
});
test('rejects tampering and unprojected additions',()=>{
  const changed=rows(); changed[1].data='a'+changed[1].data.slice(1);
  assert.throws(()=>decodeRailwayReport(changed,options));
  assert.throws(()=>decodeRailwayReport(rows(),{...options,expectedReportId:'e'.repeat(64)}));
  const unsafe={...report,note:secret};assert.throws(()=>encodeRailwayReport({slot,report:unsafe,reportId:digest(unsafe),batch}));
  assert.throws(()=>projectRailwayReport({...raw,items:[{item_id:secret}]}));
});
