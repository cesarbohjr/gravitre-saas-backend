import { currentPlatform } from "../lib/platform"
import { Icon } from "../ui/icons"

/*
 * Driving mode, native design slice 6 (founder's design, 2026-12-10): layout only.
 *
 * Not reachable from the app yet, on purpose. Driving mode must work without taps (FRONT-007.D1),
 * and the phone's Talk needs a tap every turn. The states shown here come from the Voice engine's
 * hands-free contract, which Voice has not published, so nothing in the app opens this screen and
 * nothing here starts the microphone. It is rendered only by tests and the dev-only e2e page.
 *
 * Driving rules this layout keeps (FRONT_007_DRIVING_AND_AUTOMOTIVE.md):
 * - state only: no answer text, transcript or message content while driving;
 * - approvals are never decided here: Core's waiting count is shown as waiting until parked,
 *   and the line opens nothing;
 * - nothing asks the driver to pick up the phone;
 * - "saved in Ask" is said only when the caller knows Core saved the conversation.
 */

export type DrivingState = "listening" | "answering" | "paused"

export interface DrivingProps {
  state: DrivingState
  /** The workspace name Core sent, or null when it isn't known. */
  workspace: string | null
  /** Core's count of approvals waiting in this workspace; null when Core hasn't answered. */
  waiting: number | null
  /** Listening only: whether the microphone is muted. */
  muted?: boolean
  /** Paused only: true when Core confirmed the conversation is saved. */
  saved?: boolean
  /** Paused only: why the conversation paused. */
  reason?: "call" | "audio"
  onMute?: () => void
  onStop?: () => void
  onResume?: () => void
  onEnd: () => void
}

const HEADINGS: Record<DrivingState, string> = {
  listening: "Listening",
  answering: "Answering",
  paused: "Paused",
}

/** The waiting line, from Core's count: nothing when there is nothing waiting or no answer yet. */
export function waitingLine(waiting: number | null): string | null {
  if (waiting === null || !Number.isFinite(waiting) || waiting <= 0) return null
  return waiting === 1 ? "1 approval waits until you’re parked" : `${waiting} approvals wait until you’re parked`
}

export function drivingHeading(state: DrivingState, saved: boolean): string {
  return state === "paused" && saved ? "Paused and saved" : HEADINGS[state]
}

export function drivingSub(state: DrivingState, opts: { muted?: boolean; saved?: boolean; reason?: "call" | "audio" } = {}): string {
  if (state === "listening") return opts.muted ? "Muted. Gravitre can't hear you." : "Just talk. Nothing to read."
  if (state === "answering") return "Say “stop” to interrupt."
  const why = opts.reason === "audio" ? "Another app is using the audio." : "A call came in."
  return opts.saved ? `${why} Your conversation is saved in Ask.` : why
}

export function Driving({ state, workspace, waiting, muted = false, saved = false, reason = "call", onMute, onStop, onResume, onEnd }: DrivingProps) {
  const android = currentPlatform() === "android"
  const line = waitingLine(waiting)
  const heading = drivingHeading(state, saved)
  return (
    <main className="screen">
      <section className="detail drive" aria-label="Driving mode">
        <div className="detail-page drive-page" data-state={state} data-muted={muted ? "true" : undefined}>
          <p className="drive-pill">
            <Icon name="car" size={22} />
            <span>{workspace ? `Driving · ${workspace}` : "Driving"}</span>
          </p>
          <div className="drive-orb-wrap" aria-hidden="true">
            <span className="drive-orb">{state === "answering" ? <Icon name="wave" size={64} /> : null}</span>
          </div>
          <div className="drive-says" role="status" aria-live="polite">
            <h2 className="drive-h">{heading}</h2>
            <p className="drive-sub">{drivingSub(state, { muted, saved, reason })}</p>
          </div>
          {line ? (
            <p className="drive-wait">
              <Icon name="shield" size={20} />
              <span>{line}</span>
            </p>
          ) : null}
          {state === "paused" ? (
            <div className="drive-bar paused">
              {onResume ? (
                <button type="button" className="btn primary drive-resume" onClick={onResume}>
                  <Icon name="play" size={22} />
                  Resume
                </button>
              ) : null}
              <button type="button" className="btn drive-end-quiet" onClick={onEnd}>End</button>
            </div>
          ) : (
            <div className="drive-bar">
              {state === "listening" && onMute ? (
                <span className="tb-side">
                  <button type="button" className="round" aria-pressed={muted} onClick={onMute}>
                    <Icon name="micoff" />
                    <span className="sr-only">Mute</span>
                  </button>
                  <span className="tb-l" aria-hidden="true">{muted ? "Muted" : "Mute"}</span>
                </span>
              ) : state === "answering" && onStop ? (
                <span className="tb-side">
                  <button type="button" className="round" onClick={onStop}>
                    <Icon name="stop" />
                    <span className="sr-only">Stop</span>
                  </button>
                  <span className="tb-l" aria-hidden="true">Stop</span>
                </span>
              ) : (
                <span />
              )}
              <button type="button" className="btn danger drive-end" onClick={onEnd}>
                {android ? <Icon name="hangup" size={26} /> : null}
                End
              </button>
              <span />
            </div>
          )}
        </div>
      </section>
    </main>
  )
}
