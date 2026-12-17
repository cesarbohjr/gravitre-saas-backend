import { expect,it } from "vitest"
import type { ObjectiveProgress, ObjectiveResearchControl } from "@/lib/api"
import { researchControl } from "@/lib/goals/research-control"
const control={kind:"confirm_target",objectiveId:"goal",revisionId:"rev",evidenceFingerprint:"a".repeat(64),executionAuthorized:false,target:{value:100,currency:"USD",window:{kind:"dated",timezone:"UTC",start:"2027-01-01",end:"2027-01-31"}}} as ObjectiveResearchControl
const p={status:"draft",objectiveId:"goal",revisionId:"rev",researchControl:control} as ObjectiveProgress
it("only offers a control exactly bound by Core",()=>{
  expect(researchControl(p)).toEqual(control)
  expect(researchControl({...p,revisionId:"changed"})).toBeNull()
  expect(researchControl({...p,objectiveId:"other"})).toBeNull()
  expect(researchControl({...p,researchControl:undefined})).toBeNull()
  expect(researchControl({...p,status:"active"})).toBeNull()
})
