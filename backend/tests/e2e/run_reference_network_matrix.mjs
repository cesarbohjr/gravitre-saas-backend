import {spawnSync} from 'node:child_process'
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs'
import {profiles,netemArgs} from './reference-network-matrix.mjs'
const codec=process.env.REFERENCE_CODEC_MATRIX==='1'
const out=codec?'reference-codec-evidence':'reference-network-evidence';mkdirSync(out,{recursive:true})
const tc=(args)=>spawnSync('sudo',['-n','tc',...args],{encoding:'utf8'})
const results=[]
try{
 const initial=tc(['qdisc','show','dev','lo'])
 if(initial.status!==0||!/qdisc noqueue /.test(initial.stdout))throw Error('expected unmodified loopback qdisc on disposable CI runner')
 for(const p of profiles){
  const apply=tc(['qdisc','replace','dev','lo','root','netem',...netemArgs(p)])
  const row={profile:p,applyStatus:apply.status,applyError:apply.stderr}
  results.push(row)
  if(apply.status!==0)continue
  try{
   row.before=tc(['-s','qdisc','show','dev','lo']).stdout
   const child=spawnSync(process.execPath,[codec?'backend/tests/e2e/run_reference_codec_matrix.mjs':'backend/tests/e2e/run_reference_media_identity.mjs'],{encoding:'utf8',timeout:codec?900000:360000,env:{...process.env,REFERENCE_REPEAT:'3',REFERENCE_NETWORK_PROFILE:p.id,REFERENCE_OUTPUT:out+'/'+p.id+'.json'}})
   row.exit=child.status;row.signal=child.signal;row.error=child.error?.message;row.stderr=child.stderr?.slice(-4000)
   row.after=tc(['-s','qdisc','show','dev','lo']).stdout
   if(existsSync(out+'/'+p.id+'.json')){
    const evidence=JSON.parse(readFileSync(out+'/'+p.id+'.json','utf8'))
    row.passed=evidence.passed===true&&evidence.sourceSha===process.env.GITHUB_SHA&&evidence.trials.length===(codec?24:6)
    row.trialCount=evidence.trials.length
   }
  }finally{const clean=tc(['qdisc','del','dev','lo','root']);row.cleanup=clean.status;if(clean.status!==0)throw Error('qdisc cleanup failed')}
 }
}finally{
 writeFileSync(out+'/matrix.json',JSON.stringify({sourceSha:process.env.GITHUB_SHA,scope:'Linux loopback IP impairment, both RTC peers in one browser; not mobile or WAN certification',profiles:results,promotionEligible:false,passed:results.length===profiles.length&&results.every(r=>r.passed&&r.cleanup===0)},null,2))
}
if(results.length!==profiles.length||results.some(r=>!r.passed||r.cleanup!==0))process.exitCode=1
