import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {runCompatibility} from './compat_launcher.mjs';
import {runShadow} from './shadow_runtime.mjs';

const scope={environmentId:'isolated-env',serviceId:'isolated-service'};
const now=1796952600123, slot=1796952600000,head='a'.repeat(40),tree='b'.repeat(40);
const event={event:'agent4.safeguard',status:'pass',renewalExercised:true,duplicate:false,slot,development:head,tree};
const shadow='process.stdout.write("test")';
const manifestKey='AUDITOR_SHADOW_MANIFEST_B64';
const manifest=Buffer.from('synthetic manifest bytes').toString('base64');
const env={RAILWAY_ENVIRONMENT_ID:scope.environmentId,RAILWAY_SERVICE_ID:scope.serviceId,RAILWAY_VOLUME_MOUNT_PATH:'/data/agent4',AUDITOR_SHADOW_ENTRY_B64:Buffer.from(shadow).toString('base64'),[manifestKey]:manifest,NOT_FOR_SHADOW:'fixture-value'};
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

test('canonical legacy manifest takes precedence and shards do not reach child or logs',async()=>{
 const first='not-valid!',second='synthetic-shard-value';
 const x=await exercise({env:{...env,[manifestKey+'_PART_1']:first,[manifestKey+'_PART_2']:second}});
 assert.equal(x.calls.length,1);
 const forwarded=x.calls[0][2].env;
 assert.equal(forwarded[manifestKey],manifest);
 assert.equal(Object.hasOwn(forwarded,manifestKey+'_PART_1'),false);
 assert.equal(Object.hasOwn(forwarded,manifestKey+'_PART_2'),false);
 for(const value of [manifest,first,second,'fixture-value'])assert.equal(x.output.includes(value),false);
});
test('two bounded slices reconstruct one canonical manifest only for the shadow child',async()=>{
 const { [manifestKey]:_,...base }=env;
 const joined=Buffer.alloc(32588,173).toString('base64');
 const first=joined.slice(0,21725),second=joined.slice(21725);
 const x=await exercise({env:{...base,[manifestKey+'_PART_1']:first,[manifestKey+'_PART_2']:second}});
 assert.equal(x.status,0);
 assert.equal(x.calls.length,1);
 const forwarded=x.calls[0][2].env;
 assert.equal(forwarded[manifestKey],joined);
 assert.equal(Object.hasOwn(forwarded,manifestKey+'_PART_1'),false);
 assert.equal(Object.hasOwn(forwarded,manifestKey+'_PART_2'),false);
 for(const value of [first,second,'fixture-value'])assert.equal(x.output.includes(value),false);
});
test('missing, oversized, malformed or noncanonical transport refuses a shadow without exposing data',async()=>{
 const { [manifestKey]:_,...base }=env;
 for(const [a,b,full] of [[undefined,undefined],[manifest.slice(0,5),undefined],['YQ==','YQ=='],['Y','R=='],['A'.repeat(24001),'AAA'],['AAAA','A'.repeat(24004)],['Y','Q==\n'],['Y','Q==','bad-alphabet!']]){
   const split={...base,[manifestKey+'_PART_1']:a,[manifestKey+'_PART_2']:b};
   if(full!==undefined)split[manifestKey]=full;
   const x=await exercise({env:split});
   assert.equal(x.status,0);
   assert.equal(x.calls.length,0);
   assert.match(x.output,/"reason":"manifest_unavailable"/);
   assert.equal(x.output.includes('fixture-value'),false);
   if(a?.length>4)assert.equal(x.output.includes(a),false);
   if(b?.length>4)assert.equal(x.output.includes(b),false);
 }
});
