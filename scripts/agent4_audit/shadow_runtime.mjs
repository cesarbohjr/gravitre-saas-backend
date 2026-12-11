import {readFile, mkdir, lstat, statfs} from 'node:fs/promises';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createAuditorTokenIssuer,diagnoseIssuerFailure} from './github_app_issuer.mjs';
import {runScheduledReport,retrieveScheduledReport} from './scheduled_report.mjs';
import {makeReport} from './report.mjs';
import {projectRailwayReport,encodeRailwayReport} from './private_report_export.mjs';

const mount='/data/agent4';
const sha=/^[a-f0-9]{40}$/;
const MIN_FREE=8*1024*1024;

export async function runShadow({
  env,manifest,emit,scope,volume=mount,fs={mkdir,lstat,statfs},
  tokenIssuer=createAuditorTokenIssuer,
  scheduled=runScheduledReport, retrieve=retrieveScheduledReport
}) {
  const slot=Number(env.AUDITOR_SHADOW_SLOT),head=env.AUDITOR_SHADOW_SHA,tree=env.AUDITOR_SHADOW_TREE;
  const fail=(reason,tokenRenewed=false,issuerDiagnostic)=>{emit({event:'agent4.report_shadow',status:'fail',reason,slot,tokenRenewed,...(issuerDiagnostic?{issuerDiagnostic}:{})});return false;};
  if(!scope?.serviceId||!scope?.environmentId||env.RAILWAY_SERVICE_ID!==scope.serviceId||env.RAILWAY_ENVIRONMENT_ID!==scope.environmentId||
     env.RAILWAY_VOLUME_MOUNT_PATH!==mount||!Number.isSafeInteger(slot)||slot<=0||slot%600000!==0||
     !sha.test(head??'')||!sha.test(tree??'')) return fail('runtime_binding');
  if(!manifest||!sha.test(manifest.plan_ref??'')||!Array.isArray(manifest.items)||manifest.items.length>500)
    return fail('manifest_invalid');
  let tokenRenewed=false,issue,issuerDiagnostic;
  try{issue=tokenIssuer({env});}catch{return fail('issuer_configuration');}
  const issueToken=async()=>{try{const t=await issue();tokenRenewed=true;return t;}catch(e){issuerDiagnostic=diagnoseIssuerFailure(e);throw new Error('token_issuance_unavailable');}};
  const directory=join(volume,'reporting-v1');
  let phase='storage_preflight';
  try {
    if(!(await fs.lstat(volume)).isDirectory())return fail('storage_mount');
    const cap=await fs.statfs(volume);
    if(!Number.isSafeInteger(cap.bavail*cap.bsize)||cap.bavail*cap.bsize<MIN_FREE) return fail('storage_headroom');
    try {await fs.mkdir(directory,{mode:0o700});}catch(e){if(e.code!=='EEXIST')throw e;}
    const d=await fs.lstat(directory);
    if(!d.isDirectory()||(d.mode&0o077)!==0) return fail('storage_directory');
    const check=(m,e)=>{
      if(e.development_sha!==head||e.development_tree!==tree) throw Error('source_drift');
      return projectRailwayReport(makeReport(m,e));
    };
    // The coverage index is pinned to the Plan source, not baked to one development branch head.
    const refreshed={...manifest,development_sha:head};
    phase='scheduled_report';
    const r=await scheduled({directory,slot,manifest:refreshed,issueToken,reporter:check});
    if(r.state!=='written')return r.reason==='token_issuance_unavailable'?fail('token_unavailable',tokenRenewed,issuerDiagnostic):fail('report_not_written',tokenRenewed);
    if(r.development_sha!==head||r.development_tree!==tree)return fail('persisted_source_mismatch',tokenRenewed);
    phase='independent_export';
    const stored=await retrieve({directory,slot,reportId:r.report_id});
    if(!stored)return fail('readback_not_found',tokenRenewed);
    const chunks=encodeRailwayReport({slot,report:stored.report,reportId:r.report_id});
    for(const c of chunks) emit(c);
    emit({event:'agent4.report_shadow',status:'pass',slot,report_id:r.report_id,development:head,tree,exportBatch:chunks[0].batch,chunkCount:chunks.length,
      replay:r.replay,tokenRenewed,actionsInventory:r.actions_inventory});
    return true;
  }catch{return fail(phase,tokenRenewed);}
}

if(process.argv[1]&&fileURLToPath(import.meta.url)===process.argv[1]) {
  const emit=(x)=>console.log(JSON.stringify(x));
  try{
    const manifest=JSON.parse(await readFile(join(dirname(process.argv[1]),'coverage.json'),'utf8'));
    if(!await runShadow({env:process.env,manifest,emit,scope:JSON.parse(await readFile(join(dirname(process.argv[1]),'scope.json'),'utf8'))}))process.exitCode=1;
  } catch {emit({event:'agent4.report_shadow',status:'fail',reason:'startup_bundle'});process.exitCode=1;}
}
