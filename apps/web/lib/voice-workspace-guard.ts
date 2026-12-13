import { readSelectedWorkspace, subscribeSelectedWorkspace } from "@/lib/selected-workspace"

/**
 * A live voice session belongs to the workspace it started in: the socket carries no workspace
 * scope (Core decision pending, #638 request 7669163018). Until Core binds or checks it, the
 * client ends the session the moment the selected org or environment changes.
 */
export const VOICE_ENDED_WORKSPACE_SWITCH = "Voice ended because you switched workspace. Start it again to talk here."

/** Calls onSwitch once when the selected workspace differs from the one at subscribe time. */
export function watchWorkspaceSwitch(onSwitch: () => void): () => void {
  const startedIn = readSelectedWorkspace()
  let fired = false
  return subscribeSelectedWorkspace(() => {
    if (fired || readSelectedWorkspace() === startedIn) return
    fired = true
    onSwitch()
  })
}
