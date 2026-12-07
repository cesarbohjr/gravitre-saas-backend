"use client"

import { useParams } from "next/navigation"
import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"

import { ShotAuthProvider } from "../../shot-auth"

/** A measurable Goal's progress (Core objective) for capture. */
export default function Page() {
  const { objectiveId } = useParams<{ objectiveId: string }>()
  return (
    <ShotAuthProvider>
      <ObjectiveGoalPage objectiveId={objectiveId} />
    </ShotAuthProvider>
  )
}
