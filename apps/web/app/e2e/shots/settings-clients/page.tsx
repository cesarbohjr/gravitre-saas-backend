import { Suspense } from "react"

import { ShotSurface } from "../shot-view"

/** Settings > Clients (MSP partner program) under the fixture harness. */
export default function Page() {
  return (
    <Suspense fallback={null}>
      <ShotSurface name="settings-clients" />
    </Suspense>
  )
}
