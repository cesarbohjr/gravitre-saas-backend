import { createHash, randomUUID } from 'node:crypto';
import { gzipSync, gunzipSync } from 'node:zlib';

export const EVENT='agent4.report_chunk';
const SLOT_MS=600000, MAX_BODY=384*1024, MAX_ZIP=24*1024, CHARS=1500, MAX_PARTS=Math.ceil(MAX_ZIP*4/3/CHARS);
const HEX40=/^[0-9a-f]{40}$/u, HEX64=/^[0-9a-f]{64}$/u;
const ITEM=/^(?:(?:ECO|DEC|FRONT)-[0-9]{3}|P27-[0-9]{2}|E[0-9]{2}|N[0-7]|V[0-7]|M[1-3]|FRONT-007\.(?:D(?:[1-9]|10)|C1|A1)|NEXUS-(?:DG|LEARN)-001|CR-3|QA(?:0[1-9]|1[0-2]))$/u;
const GATES=Array.from({length:12},(_,i)=>'QA'+String(i+1).padStart(2,'0'));
const STATUS=['In Progress','Blocked','Failed','Insufficient Evidence','Not Yet Eligible'];
const ACTIONS=['not_triggered','pending','failed','passed','evidence_unavailable'];
const WORKFLOW=['completed','queued','waiting','in_progress','requested','pending','action_required'];
const CONCLUSION=['success','failure','neutral','cancelled','timed_out','action_required','skipped','stale','startup_failure'];
const INVENTORY=['complete','incomplete','unavailable'];
const sha=value=>createHash('sha256').update(value).digest('hex');
const obj=x=>!!x&&typeof x==='object'&&!Array.isArray(x);
const positive=x=>Number.isSafeInteger(x)&&x>0;
const count=x=>Number.isSafeInteger(x)&&x>=0?x:0;
const enumOr=(x,v,f=null)=>v.includes(x)?x:f;
const validSlot=x=>Number.isSafeInteger(x)&&x>=0&&x%SLOT_MS===0&&Number.isFinite(new Date(x).getTime());
const validDate=x=>typeof x==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z$/u.test(x)&&Number.isFinite(Date.parse(x));
const check=(test,msg)=>{if(!test)throw new TypeError(msg);};
const exact=(x,r)=>obj(x)&&x.head_sha===r.development_sha;
const state=x=>enumOr(x,INVENTORY,'unavailable');
function workflow(x,r) {
  if(!exact(x,r)||!positive(x.id)||!positive(x.run_attempt))return null;
  return {id:x.id,head_sha:r.development_sha,run_attempt:x.run_attempt,
    status:enumOr(x.status,WORKFLOW),conclusion:enumOr(x.conclusion,CONCLUSION)};
}
const COVERAGE=['requirements_in_manifest','evaluated','examined','verified','blocked','lacking_evidence',
 'eligible_lacking_evidence','not_yet_eligible','eligibility_not_assessed','failed','in_progress'];
/** Export only numeric identifiers, public stable item IDs, known enums and digests. No arbitrary text. */
export function projectRailwayReport(r) {
  check(obj(r)&&HEX40.test(r.development_sha)&&HEX40.test(r.development_tree)&&HEX64.test(r.manifest_sha256)&&validDate(r.timestamp),'invalid report envelope');
  check(Array.isArray(r.items)&&r.items.length<=400,'too many report items');
  const ids=new Set();
  const items=r.items.map(x=>{
    check(obj(x)&&typeof x.item_id==='string'&&ITEM.test(x.item_id)&&!ids.has(x.item_id),'unknown or duplicate report item');
    ids.add(x.item_id);
    return {item_id:x.item_id,proposed_status:enumOr(x.proposed_status,STATUS,'Insufficient Evidence'),
      eligible:typeof x.eligible==='boolean'?x.eligible:null,criteria_available:x.criteria_available===true};
  });
  const qa_gates=Object.fromEntries(GATES.map(key=>{
    const g=r.qa_gates?.[key];
    return [key,{actions_state:enumOr(g?.actions_state,ACTIONS,'evidence_unavailable'),certified:false,run:workflow(g?.run,r)}];
  }));
  const s=r.supplemental_actions;
  const bound=obj(s)&&s.development_sha===r.development_sha&&s.development_tree===r.development_tree;
  const runs=[];
  const seen=new Set();
  if(bound&&Array.isArray(s.runs))for(const x of s.runs.slice(0,25)){
    const got=workflow(x,r);
    if(!got||!positive(x.workflow_id)||seen.has(got.id))continue;
    seen.add(got.id);
    const jobs=Array.isArray(x.jobs?.items)?x.jobs.items.flatMap(j=>{
      if(!exact(j,r)||!positive(j.id)||j.run_id!==got.id||j.run_attempt!==got.run_attempt)return [];
      return [{id:j.id,head_sha:r.development_sha,run_id:got.id,run_attempt:got.run_attempt,status:enumOr(j.status,WORKFLOW),conclusion:enumOr(j.conclusion,CONCLUSION)}];
    }).slice(0,40):[];
    const artifacts=Array.isArray(x.artifacts?.items)?x.artifacts.items.flatMap(a=>{
      if(!exact(a,r)||!positive(a.id)||a.run_id!==got.id||typeof a.expired!=='boolean')return [];
      return [{id:a.id,head_sha:r.development_sha,run_id:got.id,run_attempt:a.run_attempt===got.run_attempt?got.run_attempt:null,
        expired:a.expired,digest:typeof a.digest==='string'&&/^sha256:[a-f0-9]{64}$/u.test(a.digest)?a.digest:null,content_verified:false}];
    }).slice(0,20):[];
    runs.push({...got,workflow_id:x.workflow_id,jobs:{state:state(x.jobs?.state),items:jobs},artifacts:{state:state(x.artifacts?.state),items:artifacts}});
  }
  return {schema_version:1,projection:'agent4-private-railway-v1',timestamp:r.timestamp,
    development_sha:r.development_sha,development_tree:r.development_tree,manifest_sha256:r.manifest_sha256,
    actions_inventory:enumOr(r.actions_inventory,['available','unavailable'],'unavailable'),
    qa_gates,items,coverage:{...Object.fromEntries(COVERAGE.map(k=>[k,k==='verified'?0:count(r.coverage?.[k])])),authoritative_denominator_verified:false,coverage_percent:null},
    supplemental_actions:{development_sha:r.development_sha,development_tree:r.development_tree,inventory_state:bound?state(s.inventory_state):'unavailable',runs,qualifying_qa_evidence:false,certification_evidence:false}};
}
function reportBytes(slot,report){
  check(validSlot(slot),'invalid report slot');
  // Byte equality ensures logs never emit unprojected fields, not even if an unsafe caller bypasses projection.
  check(JSON.stringify(report)===JSON.stringify(projectRailwayReport(report)),'report is not the exact safe projection');
  const bytes=Buffer.from(JSON.stringify({slot,report})+'\n');
  check(bytes.length<=MAX_BODY,'report exceeds bound');
  return bytes;
}
/** Emit one batch from independently retrieved scheduled-report data. */
export function encodeRailwayReport({slot,report,reportId,batch=randomUUID()}) {
  check(typeof reportId==='string'&&HEX64.test(reportId),'invalid expected report ID');
  check(typeof batch==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/u.test(batch),'invalid audit batch ID');
  const bytes=reportBytes(slot,report);
  check(reportId===sha(bytes),'persisted report digest differs');
  const zip=gzipSync(bytes,{level:9});
  check(zip.length<=MAX_ZIP,'compressed report exceeds bound');
  const payload=zip.toString('base64');
  const total=Math.ceil(payload.length/CHARS);
  return Array.from({length:total},(_,i)=>({event:EVENT,version:1,slot,report_id:reportId,batch,index:i,count:total,data:payload.slice(i*CHARS,(i+1)*CHARS)}));
}
/** Accept Railway attributes as scalar-valued objects or [{key,value}] rows. */
export function decodeRailwayReport(rows,{expectedSlot,expectedReportId,expectedBatch}) {
  check(validSlot(expectedSlot)&&typeof expectedReportId==='string'&&HEX64.test(expectedReportId)&&
    typeof expectedBatch==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/u.test(expectedBatch),'independent completion reference required');
  check(Array.isArray(rows)&&rows.length>0&&rows.length<=MAX_PARTS,'missing or oversized report batch');
  const pieces=new Map();
  for(const raw of rows){
    let a=raw?.attributes??raw;
    if(Array.isArray(a)){
      const values={};
      for(const kv of a){
        check(typeof kv?.key==='string'&&!Object.hasOwn(values,kv.key),'duplicate log attribute');
        const val=kv.value;
        let scalar;
        if(typeof val==='string'){try{scalar=JSON.parse(val);}catch{scalar=val;}}
        else scalar=val;
        Object.defineProperty(values,kv.key,{value:scalar,enumerable:true});
      }
      a=values;
    }
    check(obj(a)&&a.event===EVENT&&a.version===1&&a.slot===expectedSlot&&a.report_id===expectedReportId&&a.batch===expectedBatch&&a.count===rows.length&&
      Number.isSafeInteger(a.index)&&a.index>=0&&a.index<a.count&&!pieces.has(a.index),'invalid, mixed, replayed, or missing chunk');
    check(typeof a.data==='string'&&a.data.length>0&&a.data.length<=CHARS&&
      /^[A-Za-z0-9+/]+={0,2}$/u.test(a.data)&&(a.index===a.count-1||a.data.length===CHARS&&!a.data.includes('=')),'invalid chunk encoding');
    pieces.set(a.index,a.data);
  }
  const joined=Array.from({length:rows.length},(_,i)=>pieces.get(i)).join('');
  const zip=Buffer.from(joined,'base64');
  check(zip.length<=MAX_ZIP&&zip.toString('base64')===joined,'invalid compressed report encoding');
  const body=gunzipSync(zip,{maxOutputLength:MAX_BODY});
  check(sha(body)===expectedReportId,'report digest mismatch');
  const x=JSON.parse(body);
  check(x.slot===expectedSlot&&body.equals(reportBytes(x.slot,x.report)),'invalid reconstructed audit');
  return {slot:x.slot,report_id:expectedReportId,report:x.report};
}
