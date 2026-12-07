import ObjectiveProgressPage from "@/app/(app)/objectives/[objectiveId]/page"

import { ShotAuthProvider } from "../../shot-auth"

/** Objective progress for capture. The page reads `useParams`, so it needs a dynamic segment. */
export default function Page() {
  return (
    <ShotAuthProvider>
      <ObjectiveProgressPage />
    </ShotAuthProvider>
  )
}
