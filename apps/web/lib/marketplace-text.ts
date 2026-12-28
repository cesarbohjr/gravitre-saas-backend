/** Listing text comes from the catalog. Say "knowledge" where it uses the abbreviation RAG. Display only. */
export function plainListingText(text: string): string
export function plainListingText(text: string | null | undefined): string | null | undefined
export function plainListingText(text: string | null | undefined) {
  if (!text) return text
  return text.replace(/\bRAG\b/g, (_word, offset: number) =>
    offset === 0 || /[.!?]\s+$/.test(text.slice(0, offset)) ? "Knowledge" : "knowledge",
  )
}
