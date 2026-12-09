/**
 * The phone app is paused and resumed far more often than a desktop window. Whenever it comes
 * back to the foreground, or the connection returns, the lists are read again from Core;
 * nothing that was in flight is sent again.
 */
export function onResume(reload: () => void): () => void {
  const visible = () => {
    if (document.visibilityState === "visible") reload()
  }
  document.addEventListener("visibilitychange", visible)
  window.addEventListener("online", reload)
  return () => {
    document.removeEventListener("visibilitychange", visible)
    window.removeEventListener("online", reload)
  }
}

export function onConnectivity(set: (online: boolean) => void): () => void {
  const on = () => set(true)
  const off = () => set(false)
  window.addEventListener("online", on)
  window.addEventListener("offline", off)
  return () => {
    window.removeEventListener("online", on)
    window.removeEventListener("offline", off)
  }
}
