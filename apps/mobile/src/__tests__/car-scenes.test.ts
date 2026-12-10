import { describe, expect, it } from "vitest"
import type { AgentJob } from "@companion/api"
import { toAssignment, type Assignment } from "@companion/model"
import { DRIVING_START, drive, type DrivingEvent, type DrivingMachine } from "../lib/driving-state"
import { carAssignmentPane, carHome, carVoice, type CarPlatform } from "../lib/car-scenes"

const READY: DrivingEvent[] = [{ kind: "ready", conversationId: "c-1", gen: 1 }, { kind: "local-ready", gen: 1 }]
const at = (events: DrivingEvent[], from: DrivingMachine = DRIVING_START) => events.reduce(drive, from)
const listening = at(READY)
const thinking = at([{ kind: "marker", marker: "bot-llm-started", gen: 1 }], listening)
const speaking = at([{ kind: "marker", marker: "bot-started-speaking", gen: 1 }], listening)
const pausedCall = at([{ kind: "native-pause", reason: "call", gen: 1 }], listening)
const pausedAudio = at([{ kind: "native-pause", reason: "audio", gen: 1 }], listening)

const job = (jobId: string, status: string, title: string, extra: Record<string, unknown> = {}): AgentJob => ({
  jobId, kind: "agent_run", status, error: null, finishedAt: null, createdAt: `2026-12-10T0${jobId.slice(1)}:00:00Z`,
  result: { action_title: title, agent_name: "Ava", agent_id: "ag-1", ...extra },
})
const CONVERSATIONS = [
  { id: "c-1", title: "Northwind Analytics outreach", preview: "SECRET draft: Dear Jordan, our price is $40k", updatedAt: "2026-12-10T09:00:00Z", createdAt: "", messageCount: 4, surface: null },
  { id: "c-2", title: "Q4 renewal notes", preview: "SECRET", updatedAt: "2026-12-10T08:00:00Z", createdAt: "", messageCount: 2, surface: null },
  { id: "c-3", title: "Invoices this week", preview: null, updatedAt: "2026-12-10T07:00:00Z", createdAt: "", messageCount: 2, surface: null },
  { id: "c-4", title: "Fourth", preview: null, updatedAt: "2026-12-10T06:00:00Z", createdAt: "", messageCount: 2, surface: null },
]
const all = (x: unknown) => JSON.stringify(x)
// Nothing on a car screen asks the driver to handle the phone (CarPlay guideline 2; FRONT-007 driving copy).
const UNSAFE = /pick up|unlock|tap |open the app|read (it|this)|check your phone/i

describe("CarPlay and Android Auto voice screens (C1, C2, C4, A2 to A4)", () => {
  it("CarPlay listening: voice control template, the founder's copy, Recent and End", () => {
    const s = carVoice(listening, "carplay")!
    expect(s.template).toBe("voice-control")
    expect(s.title).toBe("Listening")
    expect(s.subtitle).toBe("Ask about your work. Approvals stay on your phone.")
    expect(s.actions.map((a) => a.id)).toEqual(["recent", "end"])
    expect(s.actions.find((a) => a.id === "end")!.style).toBe("destructive")
  })

  it("thinking and speaking both show state only, with no answer text", () => {
    expect(carVoice(thinking, "carplay")).toMatchObject({ template: "voice-control", state: "thinking", title: "Working on it" })
    expect(carVoice(speaking, "carplay")).toMatchObject({ template: "voice-control", state: "answering", title: "Answering", subtitle: "Say “stop” to interrupt" })
    expect(carVoice(speaking, "androidauto")).toMatchObject({ template: "message", title: "Answering" })
    expect(carVoice(speaking, "androidauto")!.actions.map((a) => a.id)).toEqual(["stop", "end"])
  })

  it("Android Auto listening: message template with Mute and End", () => {
    const s = carVoice(listening, "androidauto")!
    expect(s.template).toBe("message")
    expect(s.subtitle).toBe("Ask about your work. Approvals stay on your phone.")
    expect(s.actions.map((a) => a.label)).toEqual(["Mute", "End"])
  })

  it("paused for a call: CarPlay alert, Android Auto message; Resume and End", () => {
    const cp = carVoice(pausedCall, "carplay")!
    expect(cp.template).toBe("alert")
    expect(cp.title).toBe("Paused for your call")
    expect(cp.actions.map((a) => a.id)).toEqual(["resume", "end"])
    const aa = carVoice(pausedCall, "androidauto")!
    expect(aa.template).toBe("message")
    expect(aa.actions.map((a) => a.id)).toEqual(["end", "resume"])
    expect(carVoice(pausedAudio, "carplay")).toMatchObject({ title: "Paused", subtitle: "Another app is using the audio." })
  })

  it("says the conversation is saved in Ask only when Core confirmed it", () => {
    expect(carVoice(pausedCall, "carplay")!.subtitle ?? "").not.toMatch(/saved/i)
    expect(carVoice({ ...pausedCall, saved: true }, "carplay")!.subtitle).toBe("Your conversation is saved in Ask.")
    expect(carVoice({ ...pausedCall, saved: true }, "androidauto")!.subtitle).toBe("Your conversation is saved in Ask.")
  })

  it("a failed turn is said as not finished, never as done", () => {
    const failed = at([{ kind: "marker", marker: "bot-llm-started", gen: 1 }, { kind: "turn-error", fatal: false, gen: 1 }], listening)
    const s = carVoice(failed, "carplay")!
    expect(s.title).toBe("Listening")
    expect(s.subtitle).toBe("That didn’t finish. Ask again when you’re ready.")
  })

  it("nothing before ready or after the end, so the template closes instead of showing a stale state", () => {
    for (const p of ["carplay", "androidauto"] as CarPlatform[]) {
      expect(carVoice(DRIVING_START, p)).toBeNull()
      expect(carVoice(at([{ kind: "user-end", gen: 1 }], listening), p)).toBeNull()
    }
  })

  it("no voice screen asks the driver to handle the phone", () => {
    for (const p of ["carplay", "androidauto"] as CarPlatform[])
      for (const m of [listening, thinking, speaking, pausedCall, pausedAudio, { ...pausedCall, saved: true }])
        expect(all(carVoice(m, p))).not.toMatch(UNSAFE)
  })
})

describe("car lists (C3 Recent, A1 Home)", () => {
  const jobs = [job("j1", "running", "Q4 renewal notes", { progress_percent: 43 }), job("j2", "completed", "Northwind outreach", { requires_approval: true }), job("j3", "completed", "Old done"), job("j4", "failed", "Sync invoices")].map(toAssignment)

  it("CarPlay Recent: conversations to continue by voice, titles only, never message content", () => {
    const s = carHome({ platform: "carplay", conversations: CONVERSATIONS, assignments: null, waiting: 3 })
    expect(s.template).toBe("list")
    expect(s.title).toBe("Recent")
    const voice = s.sections[0]
    expect(voice.header).toBe("Continue by voice")
    expect(voice.rows.map((r) => r.title)).toEqual(["Northwind Analytics outreach", "Q4 renewal notes", "Invoices this week"])
    expect(voice.rows[0].action).toEqual({ kind: "continue", conversationId: "c-1" })
    expect(all(s)).not.toContain("SECRET")
  })

  it("the approvals row shows Core's count, says it stays on the phone, and opens nothing", () => {
    const s = carHome({ platform: "carplay", conversations: [], assignments: null, waiting: 3 })
    const row = s.sections.flatMap((x) => x.rows).find((r) => r.id === "approvals")!
    expect(row).toMatchObject({ title: "3 approvals", subtitle: "Review them on your phone when you’re parked", action: null })
    const aa = (waiting: number) => carHome({ platform: "androidauto", conversations: null, assignments: jobs, waiting }).sections.flatMap((x) => x.rows).find((r) => r.id === "approvals")!
    expect(aa(3)).toMatchObject({ title: "3 approvals wait on your phone", subtitle: "Review when you’re parked", action: null })
    expect(aa(1).title).toBe("1 approval waits on your phone")
    // No row when nothing waits or Core hasn't answered.
    for (const waiting of [0, null]) expect(all(carHome({ platform: "carplay", conversations: [], assignments: null, waiting }))).not.toContain("approval")
  })

  it("Android Auto Home: Talk first, then active assignments opening their pane", () => {
    const s = carHome({ platform: "androidauto", conversations: null, assignments: jobs, waiting: 0 })
    expect(s.title).toBe("Gravitre")
    expect(s.headerAction).toEqual({ id: "talk", label: "Talk" })
    expect(s.sections[0].rows[0]).toMatchObject({ id: "talk", title: "Talk to Gravitre", action: { kind: "talk" } })
    const recent = s.sections.find((x) => x.header === "Recent")!
    // Finished work isn't listed; waiting and failed work is, so the driver hears it exists.
    expect(recent.rows.map((r) => r.title)).toEqual(["Northwind outreach", "Q4 renewal notes", "Sync invoices"])
    expect(recent.rows[0].action).toEqual({ kind: "assignment", id: "j2" })
    expect(recent.rows[1].subtitle).toBe("Ava · 43%")
  })

  it("a list Core didn't send leaves its section out instead of showing it empty", () => {
    const s = carHome({ platform: "carplay", conversations: null, assignments: null, waiting: null })
    expect(s.sections.find((x) => x.header === "Continue by voice")).toBeUndefined()
    expect(s.sections.flatMap((x) => x.rows).length).toBe(0)
    expect(s.empty).toBe("Say what you need. Nothing to read.")
  })

  it("no list asks the driver to handle the phone", () => {
    expect(all(carHome({ platform: "carplay", conversations: CONVERSATIONS, assignments: jobs, waiting: 2 }))).not.toMatch(UNSAFE)
    expect(all(carHome({ platform: "androidauto", conversations: CONVERSATIONS, assignments: jobs, waiting: 2 }))).not.toMatch(UNSAFE)
  })
})

describe("Android Auto assignment pane (A5)", () => {
  it("status, progress, agent and next, with no result content and no decision", () => {
    const a: Assignment = toAssignment(job("j2", "completed", "Northwind outreach", { requires_approval: true, human_input_prompt: "SECRET: send $40k quote?", summary: "SECRET summary" }))
    const p = carAssignmentPane(a)
    expect(p.template).toBe("pane")
    expect(p.title).toBe("Northwind outreach")
    expect(p.rows).toEqual([
      { label: "Status", value: "Needs approval" },
      { label: "Progress", value: "waiting on approval" },
      { label: "Agent", value: "Ava" },
      { label: "Next", value: "Approval saved for when you’re parked" },
    ])
    expect(all(p)).not.toContain("SECRET")
    expect(all(p)).not.toMatch(/Approve|Reject/)
    expect(p.actions).toEqual([])
  })

  it("a failed run's error and a finished run's summary are content: neither reaches the car", () => {
    const failed = toAssignment({ ...job("j4", "failed", "Sync invoices"), error: "SECRET: invoice INV-88 for $9,400 rejected" })
    const done = toAssignment(job("j3", "completed", "Old done", { summary: "SECRET summary of the deal" }))
    expect(failed.outcome).toContain("SECRET")
    expect(all(carAssignmentPane(failed))).not.toContain("SECRET")
    expect(all(carAssignmentPane(done))).not.toContain("SECRET")
  })

  it("running work has no Next row", () => {
    const p = carAssignmentPane(toAssignment(job("j1", "running", "Q4 renewal notes", { progress_percent: 43 })))
    expect(p.rows.map((r) => r.label)).toEqual(["Status", "Progress", "Agent"])
  })
})
