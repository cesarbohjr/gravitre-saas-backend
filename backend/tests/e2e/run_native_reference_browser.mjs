import { launchNativeReferenceBrowser } from "./native_reference_runner_pin.mjs"
import { writeFileSync } from "node:fs"
import { screenNativeReference } from "./native_reference_screening.mjs"
const {browser,runnerPin}=await launchNativeReferenceBrowser({args:["--autoplay-policy=no-user-gesture-required"]})
try{
 const page=await browser.newPage()
 await page.goto("http://127.0.0.1:8797/")
 await page.waitForFunction(()=>typeof window.runReference==="function")
 const trials=[]
 for(let i=0;i<20;i++){try{trials.push({...await page.evaluate(()=>window.runReference()),workloadId:'interrupt-recover-v1',repeat:i+1})}catch(e){trials.push({workloadId:'interrupt-recover-v1',repeat:i+1,error:String(e),localSamples:[],stats:[],server:[],inbound:[]})}}
 const screenings=trials.map(screenNativeReference)
 const failures=screenings.flatMap(({failures},i)=>failures.map(reason=>({trial:i+1,reason})))
 writeFileSync("native-reference-evidence.json",JSON.stringify({sourceSha:process.env.GITHUB_SHA,synthetic:true,runnerPin,fixture:'interrupt-recover-v1',clock:"browser callback clock; server monotonic offset estimate with RTT uncertainty",scope:"transport screening, not naturalness or final QA",trials,screenings,failures},null,2))
 if(failures.length)throw Error(JSON.stringify(failures))
}finally{await browser.close()}
