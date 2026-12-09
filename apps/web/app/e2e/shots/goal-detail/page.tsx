"use client"

import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"
import { ShotAuthProvider } from "../shot-auth"

/** A Core-measured Goal on the Goal detail surface (fixture: goal_overdue). */
export default function Page() {
  return (
    <ShotAuthProvider>
      <ObjectiveGoalPage goalId="goal_overdue" />
    </ShotAuthProvider>
  )
}
