import {spawn,spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {constants} from 'node:os';
const shaPattern=/^[0-9a-f]{40}$/;
const copyKeys=['AUDITOR_GITHUB_APP_ID','AUDITOR_GITHUB_INSTALLATION_ID','AUDITOR_GITHUB_PRIVATE_KEY','AUDITOR_GITHUB_REPOSITORY','AUDITOR_GITHUB_REF','RAILWAY_ENVIRONMENT_ID','RAILWAY_SERVICE_ID','RAILWAY_VOLUME_MOUNT_PATH'];
const manifestKey='AUDITOR_SHADOW_MANIFEST_B64';
function canonicalManifest(value,max){
 return typeof value==='string'&&value.length>0&&value.length<=max&&
  /^[A-Za-z0-9+/]+={0,2}$/.test(value)&&Buffer.from(value,'base64').toString('base64')===value;
}
function manifestForShadow(env){
 if(Object.hasOwn(env,manifestKey)){
  const value=env[manifestKey];
  return canonicalManifest(value,65536)?value:null;
 }
 const a=env[manifestKey+'_PART_1'],b=env[manifestKey+'_PART_2'];
 if(typeof a!=='string'||typeof b!=='string'||!a.length||!b.length||a.length>24000||b.length>24000||
    !/^[A-Za-z0-9+/]+$/.test(a)||!/^[A-Za-z0-9+/]+={0,2}$/.test(b))return null;
 const joined=a+b;
 return canonicalManifest(joined,48000)?joined:null;
}
export async function runCompatibility({old,digest,scope,env=process.env,limit=65000,log=process.stdout,spawnLegacy=spawn,spawnShadow=spawnSync,now=Date.now,observeAfterMs=15000}){
 const emit=r=>log.write(JSON.stringify({event:'agent4.shadow',reason:r})+'\n');
 const lifecycle=(stage,fields={})=>log.write(JSON.stringify({event:'agent4.compat_lifecycle',stage,...fields})+'\n');
 let count=0,selected=null,line='',discard=false;
 lifecycle('launcher_started');
 function completed(){
  if(!discard&&line[0]==='{'){
   let x;try{x=JSON.parse(line);}catch{}
   if(x?.event==='agent4.safeguard'){
    count++; const t=now();
    if(x.status==='pass'&&x.duplicate===false&&x.renewalExercised===true&&
       Number.isSafeInteger(x.slot)&&x.slot>0&&x.slot%600000===0&&x.slot<=t&&t-x.slot<=900000&&
       typeof x.development==='string'&&typeof x.tree==='string'&&
       shaPattern.test(x.development)&&shaPattern.test(x.tree))selected=x;
   }
  }
  line='';discard=false;
 }
 const p=spawnLegacy('/bin/sh',['-c',old],{stdio:['inherit','pipe','inherit'],env});
 p.stdout.on('data',buf=>{
  if(!log.write(buf)){p.stdout.pause();log.once('drain',()=>p.stdout.resume());}
  const lines=buf.toString('utf8').split('\n');
  for(let i=0;i<lines.length;i++){
   if(!discard){
    if(line.length+lines[i].length<=4096)line+=lines[i];else {line='';discard=true;}
   }
   if(i<lines.length-1)completed();
  }
 });
 const wait=setTimeout(()=>lifecycle('primary_still_running',{records:count,qualified:Boolean(selected)}),observeAfterMs);
 wait.unref();
 const r=await new Promise(resolve=>{
  p.once('error',()=>resolve({code:126,spawnError:true}));p.once('close',(code,signal)=>resolve({code,signal}));
 });
 clearTimeout(wait);
 if(line||discard)completed();
 const primaryExit=Number.isInteger(r.code)?r.code:128+(constants.signals[r.signal]||1);
 lifecycle(r.spawnError?'primary_spawn_failed':'primary_closed',{exitCode:primaryExit,records:count,qualified:Boolean(selected)});
 if(r.code!==0)return primaryExit;
 if(count!==1||!selected){emit('no_qualified_primary_slot');return 0;}
 try{
  if(!scope?.environmentId||!scope?.serviceId||env.RAILWAY_ENVIRONMENT_ID!==scope.environmentId||
     env.RAILWAY_SERVICE_ID!==scope.serviceId||env.RAILWAY_VOLUME_MOUNT_PATH!=='/data/agent4'){emit('wrong_scope');return 0;}
  const encoded=env.AUDITOR_SHADOW_ENTRY_B64;
  if(typeof encoded!=='string'||encoded.length>65536||!/^[A-Za-z0-9+/=]+$/.test(encoded)){emit('payload_unavailable');return 0;}
  const bytes=Buffer.from(encoded,'base64');
  if(!/^[0-9a-f]{64}$/.test(digest)||createHash('sha256').update(bytes).digest('hex')!==digest){emit('payload_mismatch');return 0;}
  const childEnv=Object.fromEntries(copyKeys.filter(k=>Object.hasOwn(env,k)).map(k=>[k,env[k]]));
  const manifest=manifestForShadow(env);
  if(manifest===null){emit('manifest_unavailable');return 0;}
  childEnv[manifestKey]=manifest;
  Object.assign(childEnv,{AUDITOR_SHADOW_SLOT:String(selected.slot),AUDITOR_SHADOW_SHA:selected.development,AUDITOR_SHADOW_TREE:selected.tree});
  const z=spawnShadow(process.execPath,['--input-type=module','-e',bytes.toString('utf8')],{stdio:['ignore','inherit','inherit'],env:childEnv,timeout:limit,killSignal:'SIGKILL'});
  emit(z.status===0?'completed':z.error?.code==='ETIMEDOUT'?'timeout':'failed');
 }catch {emit('failed');}
 return 0;
}
