import { Suspense } from "react"

import { ShotSurface } from "../shot-view"

/** Settings > Enterprise (command center) under the fixture harness; reads `?section=` like the app. */
export default function Page() {
  return (
    <Suspense fallback={null}>
      <ShotSurface name="settings-enterprise" />
    </Suspense>
  )
}
