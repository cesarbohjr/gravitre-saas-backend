import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {runCompatibility} from './compat_launcher.mjs';
import {runShadow} from './shadow_runtime.mjs';

const scope={environmentId:'isolated-env',serviceId:'isolated-service'};
const now=1796952600123, slot=1796952600000,head='a'.repeat(40),tree='b'.repeat(40);
const event={event:'agent4.safeguard',status:'pass',renewalExercised:true,duplicate:false,slot,development:head,tree};
const shadow='process.stdout.write("test")';
const env={RAILWAY_ENVIRONMENT_ID:scope.environmentId,RAILWAY_SERVICE_ID:scope.serviceId,RAILWAY_VOLUME_MOUNT_PATH:'/data/agent4',AUDITOR_SHADOW_ENTRY_B64:Buffer.from(shadow).toString('base64'),NOT_FOR_SHADOW:'fixture-value'};
const digest=createHash('sha256').update(shadow).digest('hex');
const shell=(items,code=0)=>items.map(x=>"printf '%s\\n' '"+JSON.stringify(x)+"'").join(';')+';exit '+code;
async function exercise(overrides={}) {
  const got=[], calls=[];
  const status=await runCompatibility({
    old:shell([event]),digest,scope,env,now:()=>now,log:{write(s){got.push(String(s));return true;}},
    spawnShadow(...args){calls.push(args);return {status:0};},...overrides});
  return {status,calls,output:got.join('')};
}

test('passes exactly one prior safe slot with sanitized service env',async()=>{
 const x=await exercise();
 assert.equal(x.status,0);assert.equal(x.calls.length,1);
 const records=x.output.trim().split('\n').map(line=>JSON.parse(line));
 assert.deepEqual(records.slice(0,3),[
  {event:'agent4.compat_lifecycle',stage:'launcher_started'},
  event,
  {event:'agent4.compat_lifecycle',stage:'primary_closed',exitCode:0,records:1,qualified:true},
 ]);
 const env=x.calls[0][2].env;
 assert.equal(env.AUDITOR_SHADOW_SLOT,String(slot));assert.equal(env.AUDITOR_SHADOW_SHA,head);
 assert.equal(env.AUDITOR_SHADOW_TREE,tree);assert.equal(env.NOT_FOR_SHADOW,undefined);
});
test('failed, duplicate, invalid or multiple old slots never start shadow',async()=>{
 for(const [events,code] of [[[event],17],[[event,event],0],[[{...event,duplicate:true}],0],[[{...event,development:[head]}],0],[[{...event,renewalExercised:false}],0]]){
  const x=await exercise({old:shell(events,code)});assert.equal(x.status,code);assert.equal(x.calls.length,0);
 }
});
test('do not run a bad-pinned payload or any other service',async()=>{
 for(const v of [{digest:'0'.repeat(64)},{env:{...env,RAILWAY_SERVICE_ID:'other'}}]){
  const x=await exercise(v);assert.equal(x.status,0);assert.equal(x.calls.length,0);
 }
});
test('a shadow failure leaves primary exit status and old telemetry intact',async()=>{
 const x=await exercise({spawnShadow:()=>({status:null,error:{code:'ETIMEDOUT'}})});
 assert.equal(x.status,0);assert.ok(x.output.includes(JSON.stringify(event)));
 assert.ok(x.output.includes('"reason":"timeout"'));
});
test('volume exhaustion is explicit before issuer or report creation',async()=>{
 const log=[];
 const ok=await runShadow({env:{...env,AUDITOR_SHADOW_SLOT:String(slot),AUDITOR_SHADOW_SHA:head,AUDITOR_SHADOW_TREE:tree},
   scope,manifest:{plan_ref:'c'.repeat(40),items:[]},emit:x=>log.push(x),tokenIssuer:()=>async()=>{throw Error('not expected');},
   fs:{lstat:async()=>({isDirectory:()=>true}),statfs:async()=>({bsize:4096,bavail:1})},
   scheduled:async()=>{throw Error('not expected')}});
 assert.equal(ok,false); assert.equal(log[0].reason,'storage_headroom');
});

test('nonzero legacy exit is visible and still never runs shadow',async()=>{
 const x=await exercise({old:shell([event],17)});
 assert.equal(x.status,17);
 assert.equal(x.calls.length,0);
 assert.match(x.output,/"stage":"primary_closed","exitCode":17,"records":1,"qualified":true/);
});
test('one bounded observation distinguishes a qualified record from legacy exit',async()=>{
 const {EventEmitter}=await import('node:events');
 const p=new EventEmitter();
 p.stdout=new EventEmitter();
 const run=exercise({observeAfterMs:1,spawnLegacy:()=>p});
 p.stdout.emit('data',Buffer.from(JSON.stringify(event)+'\n'));
 // This timer keeps the fixture alive; no real child is required.
 await new Promise(resolve=>setTimeout(resolve,15));
 p.emit('close',17);
 const x=await run;
 assert.equal(x.calls.length,0);
 assert.match(x.output,/"stage":"primary_still_running","records":1,"qualified":true/);
 assert.match(x.output,/"stage":"primary_closed","exitCode":17/);
});
