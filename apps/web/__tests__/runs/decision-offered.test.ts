import { expect, it } from "vitest"
import { decisionOffered } from "@/lib/runs/decision-offered"

it("offers the decision to anyone who may approve changes, not to admins alone", () => {
  expect(decisionOffered({ status: "pending_approval", viewerCanApprove: true }, true)).toBe("start")
  expect(decisionOffered({ status: "awaiting_approval", viewerCanApprove: true }, true)).toBe("step")
  expect(decisionOffered({ status: "pending_approval", viewerCanApprove: true }, false)).toBeNull()
})

it("lets someone who isn't an approver reject a start, and a step only in a Goal's run they asked for", () => {
  expect(decisionOffered({ status: "pending_approval", viewerCanApprove: false }, true)).toBe("start")
  expect(decisionOffered({ status: "awaiting_approval", viewerCanApprove: false }, true)).toBeNull()
  expect(decisionOffered({ status: "awaiting_approval", fromGoal: true, viewerCanApprove: false, startedByViewer: true }, true)).toBe("step")
  expect(decisionOffered({ status: "awaiting_approval", fromGoal: true, viewerCanApprove: false, startedByViewer: false }, true)).toBeNull()
  expect(decisionOffered({ status: "awaiting_approval", viewerCanApprove: false, startedByViewer: true }, true)).toBeNull()
})

it("doesn't offer a rejection Core would refuse", () => {
  const mine = { status: "awaiting_approval", fromGoal: true, viewerCanApprove: false, startedByViewer: true }
  expect(decisionOffered({ ...mine, viewerCanReject: false }, true)).toBeNull()
  expect(decisionOffered({ ...mine, viewerCanReject: true }, true)).toBe("step")
})

it("offers nothing once the run isn't waiting", () => {
  for (const status of ["running", "completed", "cancelled", "failed"])
    expect(decisionOffered({ status, viewerCanApprove: true }, true)).toBeNull()
})
