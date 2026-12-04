/** Session-local browser network policy for the offline joined test only. */
export function createJoinedNetworkPolicy(pageOrigin: string, socketOrigin: string) {
  const inputs = [pageOrigin, socketOrigin].map(value => new URL(value))
  for (const origin of inputs) {
    if (origin.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(origin.hostname) ||
        origin.username || origin.password || origin.pathname !== "/" || origin.search || origin.hash) {
      throw new Error("Joined browser origins must be explicit local HTTP fixtures")
    }
  }
  const origins = new Set(inputs.map(input => input.origin))
  const sockets = new Set(inputs.map(input => input.origin.replace(/^http:/, "ws:")))
  return (target: string, type: "http" | "socket") => {
    let url: URL
    try { url = new URL(target) } catch { return false }
    if (url.username || url.password) return false
    return type === "http" ? origins.has(url.origin) && url.protocol === "http:"
      : sockets.has(url.origin) && url.protocol === "ws:"
  }
}
