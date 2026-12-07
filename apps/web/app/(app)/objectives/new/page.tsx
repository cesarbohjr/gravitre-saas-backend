import { redirect } from "next/navigation"

/** Goals is the customer destination; objectives stay Core's canonical record. Keeps old links working. */
export default async function LegacyNewObjective({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams
  const q = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (typeof value === "string") q.set(key, value)
    else if (Array.isArray(value)) value.forEach((v) => q.append(key, v))
  }
  const query = q.toString()
  redirect(query ? `/goals/new?${query}` : "/goals/new")
}
