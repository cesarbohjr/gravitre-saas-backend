import { isNewer, type DesktopRelease } from "./api"
import { safeLink } from "./links"

/**
 * What the desktop app tells the person about updates. Preparation only: it reads the published
 * release file and points to the download page. It never downloads, installs or verifies a build;
 * that waits for a signed updater, which needs signing keys and a release decision first.
 */
export type UpdatePlan =
  | { kind: "unknown" }
  | { kind: "current" }
  | { kind: "available"; version: string; notesUrl: string | null }
  | { kind: "required"; version: string; minimum: string; notesUrl: string | null }

const VERSION = /^\d+(\.\d+){0,3}$/

export function updatePlan(current: string | null, release: DesktopRelease | null, appBase: string): UpdatePlan {
  if (!current || !release || !VERSION.test(release.version) || !VERSION.test(current)) return { kind: "unknown" }
  const notesUrl = release.notes ? safeLink(appBase, release.notes)?.url ?? null : null
  if (release.minimum && VERSION.test(release.minimum) && isNewer(release.minimum, current)) {
    return { kind: "required", version: release.version, minimum: release.minimum, notesUrl }
  }
  if (isNewer(release.version, current)) return { kind: "available", version: release.version, notesUrl }
  return { kind: "current" }
}
