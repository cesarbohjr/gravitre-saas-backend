/**
 * Whether a list hasn't answered yet. A page asks nothing until it knows who is signed in, and `isLoading` is false
 * for that moment, so "you have none yet" would show to someone who has plenty. Empty means it answered.
 */
export function stillLoading({ data, error, isLoading }: { data: unknown; error: unknown; isLoading: boolean }): boolean {
  return data === undefined && (isLoading || !error)
}
