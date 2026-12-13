# Reviewer series for D07 (candidate, not landed)

This is the accepted H1/H2 series (0001–0003) re-applied onto the pinned registration `cbe5a3101`, plus 0004.

| Patch | Commit (local) | What it does |
|---|---|---|
| 0001 | `3f32bd316` | Production factory for the Objective pending-step reviewer. Off by default. |
| 0002 | `41b7cb0b3` | H1: binds the review to the execute claim. H2: installs only with a least-privilege attestor. |
| 0003 | `64172c431` | H1 tests: the plan-edit probe really edits. Each refusal names its reason. |
| 0004 | `f0b279386` | The install probe accepts only the refusal on `organizations` itself. |

The tree at `f0b279386` is `d9ed5a5cc15f5dccfe71bcafa2a24062c0c327a4`.

## Status

**Review:** Nexus accepted 0004 for the D07 series in 2026-12-13. It fails closed. Accepting it is not approval to land the series or enable the reviewer.

**Tests:** 70 passed, made up of 41 unit (38 + 3 new), 14 factory DB (12 + 2 new), and 15 C1 and portable Goal. The knockout fails 5 tests when 0004 is removed.

**Stack evidence:** `../../d07-reviewer-wiring.json`, from the disposable stack. It contains:
- the grant audit;
- 11 install cases against the real PostgREST;
- the M1 journey run with the reviewer installed.

## The install probe matches the message exactly

The probe has the attestor key read `organizations`. The reviewer installs only when the read is refused with code `42501` **and** the message is exactly `permission denied for table organizations`. Every other outcome leaves the reviewer off:

- `permission denied to set role ...` means PostgREST cannot assume the role. The result is `attestor_role_not_assumable`.
- A refusal on another table means a row-security policy reached past a widened table grant. The result is `attestor_role_not_least_privilege`.
- An empty message gives `attestor_role_not_least_privilege`.
- Any other error code gives `attestor_credential_unverifiable`.
- A read that succeeds gives `attestor_role_not_least_privilege`.

A server running with non-English `lc_messages` returns a translated message, so it also leaves the reviewer off. That is safe and intended. **Do not loosen the match.** If a deployment needs a different locale, change the probe through its own reviewed change.

The probe runs only at install, so it only checks for privileges broader than one table. It does not prove least privilege. Provisioning still needs the human-run catalog audit in `../../reviewer-attestor-provisioning.md`.

## Not decided here

**A4.** The hosted M1 profile keeps the reviewer `not_configured`, so `A4_frozen_sla_no_nexus` stays as written.

Nexus recorded a future refinement for when the reviewer is enabled. A4's intent would also be met by a configured reviewer that is observed declining with `no_qualifying_shortlist`, with measured zeros: 0 model calls, 0 attestations and 0 handoffs. That needs its own preregistered evaluator change at the time. It has not been added.
