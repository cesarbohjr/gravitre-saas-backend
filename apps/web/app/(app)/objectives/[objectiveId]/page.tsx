import { redirect } from "next/navigation"

/** An objective is shown as its Goal (same id in Core). Keeps old links and bookmarks working. */
export default async function LegacyObjective({ params }: { params: Promise<{ objectiveId: string }> }) {
  const { objectiveId } = await params
  redirect(`/goals/${encodeURIComponent(objectiveId)}`)
}
