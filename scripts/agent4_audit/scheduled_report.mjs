import {createHash} from 'node:crypto';
import {constants} from 'node:fs';
import {lstat,open,mkdtemp,link,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {runEvidenceAudit} from './run_evidence_audit.mjs';
import {makeReport} from './report.mjs';

const SLOT = 600_000;
const CAP = 8 * 1024 * 1024;
const HASH = /^[a-f0-9]{40}$/;
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex');
const location = 'agent4-private-volume';
const object = (x) => typeof x === 'object' && x !== null && !Array.isArray(x);

function slotName(slot) {
  if (!Number.isSafeInteger(slot) || slot < 0 || slot % SLOT !== 0 ||
      !Number.isFinite(new Date(slot).getTime())) throw new TypeError('invalid audit slot');
  return 'slot-' + slot + '.json';
}
async function checkDirectory(directory) {
  const d=await lstat(directory);
  if (!d.isDirectory() || (d.mode & 0o077) !== 0) throw new TypeError('not a private report directory');
}
function decode(bytes,slot) {
  const snap=JSON.parse(bytes);
  if (!object(snap) || snap.slot!==slot || !object(snap.report) || !Number.isFinite(Date.parse(snap.report.timestamp)) ||
      !HASH.test(snap.report.development_sha) || !HASH.test(snap.report.development_tree))
    throw new TypeError('invalid stored report');
  const {report}=snap;
  return {report,metadata:{report_id:digest(bytes),storage:location,slot,timestamp:report.timestamp,
    development_sha:report.development_sha,development_tree:report.development_tree,actions_inventory:report.actions_inventory}};
}
/** Private read; optionally bind to a digest obtained from structured completion metadata. */
export async function retrieveScheduledReport({directory,slot,reportId}) {
  const name=slotName(slot);
  await checkDirectory(directory);
  let fh;
  try { fh=await open(join(directory,name),constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK); }
  catch (e) { if(e.code==='ENOENT') return null; throw e; }
  try {
    const s=await fh.stat();
    if(!s.isFile() || s.size<=0 || s.size>CAP || (s.mode&0o222)!==0) throw new TypeError('invalid report file');
    const r=decode(await fh.readFile(),slot);
    if(reportId!==undefined && r.metadata.report_id!==reportId) throw new TypeError('report digest mismatch');
    return r;
  } finally {await fh.close();}
}
async function persist({directory,slot,report}) {
  const name=slotName(slot);
  await checkDirectory(directory);
  const bytes=Buffer.from(JSON.stringify({slot,report})+'\n');
  if(bytes.length>CAP) throw new TypeError('report too large');
  const expected=decode(bytes,slot).metadata;
  const temp=await mkdtemp(join(directory,'.writing-'));
  try {
    const path=join(temp,'report');
    const fh=await open(path,'wx',0o600);
    try {
      await fh.writeFile(bytes);
      await fh.chmod(0o400);
      await fh.sync();
    } finally {await fh.close();}
    try {await link(path,join(directory,name));}
    catch(e) {if(e.code!=='EEXIST') throw e;}
    const dir=await open(directory,constants.O_RDONLY|constants.O_DIRECTORY|constants.O_NOFOLLOW);
    try {await dir.sync();}
    finally {await dir.close();}
    const saved = await retrieveScheduledReport({directory,slot});
    if (!saved) throw new Error('report missing after commit');
    return {metadata:saved.metadata,replay:saved.metadata.report_id!==expected.report_id};
  } finally {await rm(temp,{recursive:true,force:true});}
}

/**
 * Called after the existing scheduler grants one slot. Does not implement or
 * replace the supervisor, its lock, credential issuer, or deployment.
 * Checkpoint success only when this returns written; storage is authoritative
 * for replay after a process restart or an uncertain checkpoint.
 */
export async function runScheduledReport({
  directory,slot,issueToken,manifest,fetchImpl,clock=()=>new Date().toISOString(),
  audit=runEvidenceAudit,reporter=makeReport
}) {
  slotName(slot);
  const saved=await retrieveScheduledReport({directory,slot});
  if(saved) return {state:'written',replay:true,...saved.metadata};
  let token;
  try { token = await issueToken(); }
  catch {return {state:'not_written',reason:'token_issuance_unavailable'};}
  if(typeof token!=='string' || token.length===0) return {state:'not_written',reason:'token_issuance_unavailable'};
  let result;
  try {
    result=await audit({token,manifest,fetchImpl,observedAt:clock(),reporter,
      writeReport:(report)=>persist({directory,slot,report})});
  } catch {return {state:'write_unconfirmed',reason:'audit_did_not_acknowledge'};}
  if(result?.state==='written' && result?.receipt?.metadata)
    return {state:'written',replay:result.receipt.replay,...result.receipt.metadata};
  return {state:result?.state==='not_written'?'not_written':'write_unconfirmed',
    reason:'audit_report_not_acknowledged'};
}
