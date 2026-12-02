# Gravitre 3.0-C — eval lanes A / B / C (2026-09-19)

**Status:** **3.0-C GATE CLOSED (2026-09-20)** — Lane A measured; barge-in WRITE live-proven. Lanes B/C: **NOT_RUN**. No production swap.

Production serving lane is always **A_CASCADE** even if `VOICE_REALTIME_EVAL_LANE=B`.

| Lane | Path | Prod audio? | Tools |
|------|------|-------------|-------|
| A CURRENT CASCADE | Deepgram STT → `execute_task_streaming` → ElevenLabs | **Yes** | Canonical kernel only |
| B NATIVE REALTIME | Speech/audio model → same kernel for tools → audio | **No** | Provider-native tools **forbidden** |
| C HYBRID | Realtime conversation frontend + Gravitre work backend | **No** | Canonical kernel only |

Eval hypothesis if B fails governance/trace: **C**. That is not a measured winner.

Benchmark dimensions (A and B latency separate; no blended SLO): semantic accuracy, interruptions, tool correctness, Metric A, Metric B, cost, naturalness, traceability, governance, context parity, WebRTC startup/RTT/jitter/loss/reconnect/region.

## Gate closed (2026-09-20)

- Metric A not worse vs 3.0-A: **PASS (P95)** — see [gravitre-3.0-c-kickoff.md](./gravitre-3.0-c-kickoff.md).
- Metric A SLO @ re-probe: **PASS** (p50 **425** / p95 **521**).
- Metric B SLO: **NOT MET** (p50 **22729** / p95 **41933**) — documented, not blended with A.
- Barge-in WRITE: **LIVE_USER_PROVEN** — `voice.barge_in.write_gate` @ `2026-09-20T05:51:27.253Z`.

## Follow-on provider bake-off — after current A/B/C evaluation (proposed, not run)

**Sequence gate:** Complete and document the existing cascade/native/hybrid A/B/C bake-off first. Do not replace, restart, or relabel that evaluation. Only then conduct a second, provider-specific comparison to select the final voice technology or hybrid composition. This section is a planned acceptance gate, not evidence that testing or selection has occurred.

**Candidates:** (1) OpenAI native realtime speech-to-speech API, (2) Google Gemini Live API, and (3) Gravitre's best validated existing Deepgram Flux + ElevenLabs pipeline (Pipecat/LiveKit transport chosen from measured evidence). Evaluate native and hybrid configurations where feasible; retain the current cascade as control and fallback. Verify exact available API/model versions, pricing, limits, and data handling at execution time rather than freezing marketing names now.

**Method:** Same recorded and live prompts, devices, network conditions, business vocabulary, connector fixtures, and scoring rubric. Include at least one 20-minute physical iPhone session per finalist plus desktop, five-turn continuity, pauses/backchannels, repeated barge-in and correction, reconnect, text↔voice context parity, tool selection, approval/cancellation, and failure recovery. Capture end-of-user-speech to audible first response (p50/p95), interruption-to-playback-stop, task success, naturalness in blinded listening, error rates, provider/network breakdown, traceability, and total cost per successful conversation. Synthetic PCM or CI alone cannot certify physical audibility.

**Non-negotiable architecture:** Voice providers are conversation/media interfaces only. Nexus remains the shared intelligence, memory and learning layer; Core remains the canonical governed tool execution, HMAC/approval/cancellation and outcome authority. No provider-native direct business writes, speculative writes, or separate voice brain. Compare vendor-native tool delegation only through the canonical kernel.

**Decision gate:** Record reproducible runs, sample counts, confidence/variance, failure cases, independent write audits, security/privacy review, costs, and a signed winner/fallback decision. A candidate must show material end-user improvement without governance or continuity regression. Otherwise retain the incumbent and report NO_SWITCH. Owner approval and production physical acceptance are required before any rollout; no automatic production change from evaluation flags.
