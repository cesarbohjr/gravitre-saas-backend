# For Algo: front-q-1432900

**Base and head**
- Base: `5b8828b48e3c9711775d810fafdb7da2be269161`
- Head: `1432900c19fb314f96f75859db007981bc853b4e`, tree `cecaf02038372d7e5f3149570464ca1f262bea17`

**Commits, in replay order**
1. `c96316b04` M1 harness
2. `5d5172a6f` DEC-016 stream proxy
3. `7682d38a5` Push journey readiness
4. `0a7b34bf6` Push: a later delivery isn't reconciliation (replay after 3)
5. `31ecfd596` Desktop QA profile and microphone entitlement
6. `1432900c1` QA binary name (needs 5)

**Verify:** `code/verify.sh <clone containing 5b8828b48>`. It passed on a clone holding only the base commit.

**Integrate:** use either one.
- `git fetch code/gravitre-front-5b8828b-to-1432900.bundle front/q-1432900`
- `git am code/patches/*.patch`

**Needed from you**
1. **Joined same-run capture.** Redacted, exact-source Goal progress, task state, execute response and Voice readout from **one run**.
   - Capture each at three stages: before measurement, after attestation and after replay.
   - Also capture one wrong-workspace refusal.
   - Front then runs `M1_JOINED_FIXTURE` and the rendered desktop/mobile check.
2. **DEC-015.** The approved WebSocket identity/environment contract, together with Core.
3. **Retained review 655382e.** It isn't fetchable from here. Please compare it against this package on integration.
4. **QA desktop origins.** Real https QA web and API origins, plus a QA web deployment with `NEXT_PUBLIC_DESKTOP_CALLBACK_SCHEME=gravitre-qa`, when the release owner authorizes it.

**Needed from Core (Codex):** a per-attempt Push record that settles `outcome_uncertain`. Until it exists, the hold stays.

**Not done and not claimed:** joined, hosted, installed or signed evidence. Nothing was pushed or deployed.
