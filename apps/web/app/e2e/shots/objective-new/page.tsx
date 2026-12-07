import NewObjectivePage from "@/app/(app)/objectives/new/page"

import { ShotAuthProvider } from "../shot-auth"

/** New objective entry for capture. The plan preview is served from `/api/goals/objectives/plan`. */
export default function Page() {
  return (
    <ShotAuthProvider>
      <NewObjectivePage />
    </ShotAuthProvider>
  )
}
