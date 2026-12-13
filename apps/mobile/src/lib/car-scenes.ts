import type { Conversation } from "@companion/api"
import { age, progressLine, STATUS, type Assignment } from "@companion/model"
import type { DrivingMachine } from "./driving-state"

/*
 * CarPlay and Android Auto screens as plain data, from the founder's car designs (2026-12-10,
 * apps/mobile/design/phone-native-mock.html: CarPlay C1 to C4, Android Auto A1 to A5) and the
 * Driving state mapping (driving-state.ts, Voice's contract ff730e314).
 *
 * A native CarPlay scene (CPVoiceControlTemplate, CPListTemplate, CPAlertTemplate) or Android Auto
 * screen (Car App Library MessageTemplate, ListTemplate, PaneTemplate) would render these. Neither
 * exists yet and nothing in the app imports this file. FRONT_007_DRIVING_AND_AUTOMOTIVE.md:
 * - CarPlay (C1) is phase 3, after D1, D4, D5, D6 and Apple's voice-based conversation entitlement;
 * - Android Auto (A1) is Blocked: no Google category fits a conversational assistant, and listing
 *   Gravitre as messaging or media would misclassify it. These scenes are kept ready only.
 *
 * Rules kept here (CarPlay guide and Driving copy rules):
 * - state only: no answer text, and never a conversation's or assignment's content;
 * - nothing asks the driver to pick up, unlock or read the phone;
 * - approvals are counted and stay on the phone; their row opens nothing, and nothing decides one;
 * - "saved in Ask" only when Core confirmed it.
 */

export type CarPlatform = "carplay" | "androidauto"

export type CarAction = { id: string; label: string; style?: "destructive" | "primary" }

export type VoiceScene = {
  /** CarPlay: voice control (C1, C2) or alert (C4). Android Auto: message (A2 to A4). */
  template: "voice-control" | "alert" | "message"
  state: "listening" | "thinking" | "answering" | "paused"
  title: string
  subtitle: string | null
  actions: CarAction[]
}

export type RowAction = { kind: "continue"; conversationId: string } | { kind: "assignment"; id: string } | { kind: "talk" }

export type CarRow = { id: string; title: string; subtitle: string; action: RowAction | null }

export type ListScene = {
  template: "list"
  title: string
  headerAction: CarAction | null
  sections: { header: string | null; rows: CarRow[] }[]
  /** Shown when there are no rows. */
  empty: string
}

export type PaneScene = { template: "pane"; title: string; rows: { label: string; value: string }[]; actions: CarAction[] }

// Founder's copy, Dec 10: approvals stay on the phone, to be reviewed when parked.
const LISTEN_SUB = "Ask about your work. Approvals stay on your phone."
const FAILED_SUB = "That didn’t finish. Ask again when you’re ready."
const STOP_SUB = "Say “stop” to interrupt"
const SAVED = "Your conversation is saved in Ask."
const RECENT_MAX = 3

const END: CarAction = { id: "end", label: "End", style: "destructive" }

function pausedCopy(m: DrivingMachine): { title: string; subtitle: string | null } {
  const why = m.pauseReason === "audio" ? "Another app is using the audio." : m.pauseReason === "mic" ? "The microphone isn’t available." : null
  const title = m.pauseReason === "call" || m.pauseReason === null ? "Paused for your call" : "Paused"
  const parts = [why, m.saved ? SAVED : null].filter(Boolean)
  return { title, subtitle: parts.length ? parts.join(" ") : null }
}

/** The car's voice screen for this Driving state; null before ready and after the end, so the template closes. */
export function carVoice(m: DrivingMachine, platform: CarPlatform): VoiceScene | null {
  const cp = platform === "carplay"
  const voice = cp ? "voice-control" : "message"
  switch (m.state) {
    case "listening":
      return {
        template: voice,
        state: "listening",
        title: "Listening",
        subtitle: m.lastTurnFailed ? FAILED_SUB : LISTEN_SUB,
        actions: cp ? [{ id: "recent", label: "Recent" }, END] : [{ id: "mute", label: "Mute" }, END],
      }
    case "thinking":
      return { template: voice, state: "thinking", title: "Working on it", subtitle: STOP_SUB, actions: cp ? [{ id: "recent", label: "Recent" }, END] : [{ id: "stop", label: "Stop" }, END] }
    case "speaking":
      return { template: voice, state: "answering", title: "Answering", subtitle: STOP_SUB, actions: cp ? [{ id: "recent", label: "Recent" }, END] : [{ id: "stop", label: "Stop" }, END] }
    case "paused": {
      const copy = pausedCopy(m)
      const resume: CarAction = { id: "resume", label: "Resume", style: "primary" }
      const end: CarAction = { id: "end", label: "End" }
      // CarPlay's alert lists Resume first (C4); Android Auto puts the primary action last (A4).
      return { template: cp ? "alert" : "message", state: "paused", ...copy, actions: cp ? [resume, end] : [end, resume] }
    }
    default:
      return null
  }
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function approvalsRow(platform: CarPlatform, waiting: number | null): CarRow | null {
  if (waiting === null || !Number.isFinite(waiting) || waiting <= 0) return null
  const n = plural(waiting, "approval", "approvals")
  return platform === "carplay"
    ? { id: "approvals", title: n, subtitle: "Review them on your phone when you’re parked", action: null }
    : { id: "approvals", title: `${n} wait${waiting === 1 ? "s" : ""} on your phone`, subtitle: "Review when you’re parked", action: null }
}

const ACTIVE: Record<Assignment["status"], number | null> = { waiting: 0, running: 1, unconfirmed: 2, failed: 2, paused: 3, queued: 4, done: null }

/**
 * CarPlay C3 "Recent" (pushed from the voice screen) or Android Auto A1 home. A list Core didn't
 * send is left out rather than shown empty. Titles only; never a preview or result.
 */
export function carHome(input: { platform: CarPlatform; conversations: Conversation[] | null; assignments: Assignment[] | null; waiting: number | null }): ListScene {
  const approvals = approvalsRow(input.platform, input.waiting)
  const sections: ListScene["sections"] = []
  if (input.platform === "carplay") {
    if (input.conversations?.length) {
      const rows = [...input.conversations]
        .sort((a, b) => (b.updatedAt || "").localeCompare(a.updatedAt || ""))
        .slice(0, RECENT_MAX)
        .map((c): CarRow => ({ id: c.id, title: c.title || "Conversation", subtitle: age(c.updatedAt), action: { kind: "continue", conversationId: c.id } }))
      sections.push({ header: "Continue by voice", rows })
    }
    if (approvals) sections.push({ header: "On your phone", rows: [approvals] })
    return { template: "list", title: "Recent", headerAction: null, sections, empty: "Say what you need. Nothing to read." }
  }
  sections.push({ header: null, rows: [{ id: "talk", title: "Talk to Gravitre", subtitle: "Ask about your agents and their work", action: { kind: "talk" } }] })
  const active = (input.assignments ?? [])
    .filter((a) => ACTIVE[a.status] !== null)
    .sort((a, b) => ACTIVE[a.status]! - ACTIVE[b.status]! || (b.createdAt || "").localeCompare(a.createdAt || ""))
    .slice(0, RECENT_MAX)
    .map((a): CarRow => ({ id: a.id, title: a.title, subtitle: [a.agent, progressLine(a)].filter(Boolean).join(" · "), action: { kind: "assignment", id: a.id } }))
  const recent = [...active, ...(approvals ? [approvals] : [])]
  if (recent.length) sections.push({ header: "Recent", rows: recent })
  return { template: "list", title: "Gravitre", headerAction: { id: "talk", label: "Talk" }, sections, empty: "Say what you need. Nothing to read." }
}

/** Android Auto A5: one assignment's state. No result, prompt or summary text, and no decision. */
export function carAssignmentPane(a: Assignment): PaneScene {
  const rows = [
    { label: "Status", value: STATUS[a.status].label },
    { label: "Progress", value: progressLine(a) },
    ...(a.agent ? [{ label: "Agent", value: a.agent }] : []),
    ...(a.status === "waiting" ? [{ label: "Next", value: "Approval saved for when you’re parked" }] : []),
  ]
  return { template: "pane", title: a.title, rows, actions: [] }
}
