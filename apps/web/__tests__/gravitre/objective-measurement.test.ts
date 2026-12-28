import { describe, expect, it } from "vitest"
import type { BusinessMetricValue, ObjectiveProgress } from "@/lib/api"
import { objectiveMeasurement, objectiveScopeLabel, researchRequiresReview } from "@/lib/goals/objective-measurement"
const metric = {metricKey:"won_revenue", value:999, unit:"currency", currency:"USD", status:"verified", reason:null, verifiedResultCount:4, assistedResultCount:0, latestVerifiedAt:"2026-12-16"} as BusinessMetricValue
const goal = {current:null,currentStatus:"dated_measurement_unavailable",target:100,period:"month",targetWindow:{kind:"dated",timezone:"UTC",start:"2027-01-01",end:"2027-01-31"},measurementScope:"dated_measurement_unavailable",status:"draft",researchLifecycle:{status:"awaiting_target_confirmation",executionAuthorized:false,targetChangedAutomatically:false}} as ObjectiveProgress
describe("canonical objective measurement",()=>{
  it("does not display a rolling metric when dated evidence is missing",()=>{expect(objectiveMeasurement(goal,metric).value).toBe("Not yet verified"); expect(researchRequiresReview(goal)).toBe(true)})
  it("labels future target separately",()=>{expect(objectiveMeasurement({...goal,currentStatus:"not_started"},metric).value).toBe("Not started");expect(objectiveScopeLabel(goal,"last 30 days")).toBe("Jan 1 to Jan 31, 2027")})
  it("uses only the verified objective amount rather than rolling value",()=>{const v=objectiveMeasurement({...goal,current:10,currentCurrency:"USD",currentStatus:"verified"},metric);expect(v.value).toBe("$10");expect(v.state).toBe("verified")})
  it("never converts a genuinely absent scoped number to zero",()=>{expect(objectiveMeasurement({...goal,current:null,currentStatus:"scope_not_verified",targetWindow:undefined,measurementScope:"workspace_aggregate_not_audience"},metric).value).toBe("Not yet verified")})
})
