type TargetSelection = { gateId: string; evidenceFingerprint: string }

type Reading =
  | { state: "none" | "unavailable" }
  | { state: "ready"; selection: TargetSelection; key: string; amount: string; currency: string; start: string; endExclusive: string }

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null
}

export function readInRunTargetConfirmation(context: unknown): Reading {
  const gate = record(context)
  if (!gate || !("objective_target_confirmation" in gate)) return { state: "none" }
  const offer = record(gate.objective_target_confirmation)
  const target = record(offer?.target)
  if (!offer || offer.status !== "proposal" || !target ||
      typeof offer.gateId !== "string" || !offer.gateId || offer.gateId !== gate.node_id ||
      typeof offer.evidenceFingerprint !== "string" || !/^[a-f0-9]{64}$/.test(offer.evidenceFingerprint) ||
      typeof offer.currency !== "string" || !/^[A-Z]{3}$/.test(offer.currency) ||
      typeof target.value !== "string" || !/^\d+(?:\.\d+)?(?:[eE][+-]?\d{1,3})?$/.test(target.value) || !Number.isFinite(Number(target.value)) || Number(target.value) <= 0 ||
      typeof target.start !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(target.start) ||
      typeof target.endExclusive !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(target.endExclusive) ||
      target.start >= target.endExclusive) return { state: "unavailable" }
  const selection = { gateId: offer.gateId, evidenceFingerprint: offer.evidenceFingerprint }
  return {
    state: "ready", selection,
    key: JSON.stringify([offer.objectiveId, offer.revisionId, offer.environmentId, selection, offer.currency, target]),
    amount: target.value, currency: offer.currency, start: target.start, endExclusive: target.endExclusive,
  }
}
