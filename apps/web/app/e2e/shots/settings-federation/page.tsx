import { Suspense } from "react"

import { ShotSurface } from "../shot-view"

/** Settings > Federation (enterprise partner organizations) under the fixture harness. */
export default function Page() {
  return (
    <Suspense fallback={null}>
      <ShotSurface name="settings-federation" />
    </Suspense>
  )
}
