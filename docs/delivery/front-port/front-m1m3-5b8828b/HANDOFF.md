# Front handoff to Algo: Push correction first, then Goal outcome, persona paths and desktop

Base **e53a330a7** (P13 head). Algo's joined review is 1e750da. P7–P10 are not replayed and P11–P13 are not
resent. fee2a2b stays pinned. Nothing was pushed, merged, deployed, signed or distributed, and no live
provider or customer data was used. **M1, M2 and M3 are not claimed.**

## Part A: Push correction. Apply first; it stands alone.

| | |
|---|---|
| Base / tree | `e53a330a73f4d146b331014fd0744485735e4de2` / `8224c60eb1b580a3efcfb74a6b8653715fef0300` |
| Head / tree | `5a3e842fe6d7c8d5ae7ea5cd996f358121d6a300` / `00795bdf661c9be44e0dddfaa2d1c4f15f5148af` |
| Commits | 1. `5a3e842fe` Assignment push: nothing is sent unless its safeguard was saved |
| Files | 5 (pre/post sha256 in `part-a-push-correction/files.sha256`) |

`writePushHold` returns true only when the hold reads back as written. If it can't be saved, Push makes
**zero POSTs** and says in place, with focus, "Nothing was sent. This browser couldn't save the delivery
safeguard." A workspace switch before send also sends nothing ("Nothing was sent, because your workspace or
environment changed."). Not sent, refused, uncertain (held) and confirmed stay distinct. Proven on the real
page with working storage, denied storage, a quota error and a workspace switch, on desktop and phone.
Durable reconciliation stays with Core (Codex).

## Part B: Goal outcome, persona paths, desktop

| | |
|---|---|
| Base / tree | `5a3e842fe6d7c8d5ae7ea5cd996f358121d6a300` / `00795bdf661c9be44e0dddfaa2d1c4f15f5148af` |
| Head / tree | `5b8828b48e3c9711775d810fafdb7da2be269161` / `afc8ec974b1212f8780c8ce4318f71f21e692030` |
| Files | 21, **disjoint from Part A's**. Part B also applies on e53a330 without Part A (checked: 21 of 21 pre- and post-images) |

Ordered commits:
1. `f406f75c0` Goal outcome: one receipt is one write; a cancel with uncertain effect isn't plain cancelled
2. `176eb73d6` First governed Play: an unconfirmed start stays held across reloads (SMB)
3. `6c253884c` MSP partner access: an unanswered grant or removal isn't called a failure (MSP)
4. `8d7e7df34` Enterprise federation: lists and actions belong to one workspace (enterprise)
5. `5b8828b48` Desktop Voice: an unplugged chosen microphone points to Settings, not permissions (FRONT-006)

## Replay

```sh
# In a clone that contains e53a330a7 (verify.sh uses a temporary worktree and changes no branch):
part-a-push-correction/verify.sh /path/to/clone      # checksums, base tree, bundle, 1 commit, pre/post images, patch tree
git -C /path/to/clone merge --ff-only refs/front-delivery/part-a-5a3e842   # or: git am part-a-push-correction/patches/*.patch
part-b-goal-personas-desktop/verify.sh /path/to/clone
git -C /path/to/clone merge --ff-only refs/front-delivery/part-b-5b8828b   # or: git am part-b-goal-personas-desktop/patches/*.patch
```

On a tree that isn't e53a330 (for example 1e750da), run `check-preimages.sh /path/to/checkout` in each part
first. It reads only, and lists each file as same, already applied, or differs. Then apply with `git am -3`
or `combined.diff`.

## Rollback

```sh
git revert --no-edit $(tac part-b-goal-personas-desktop/ordered-commits.txt)   # back to Part A's tree 00795bdf
git revert --no-edit 5a3e842fe6d7c8d5ae7ea5cd996f358121d6a300               # back to P13's tree 8224c60e
```
Both were checked on the fresh clone and land on those exact trees (`evidence/independence-and-rollback.txt`).
Neither part has a migration or stored-data change. Part A's and Part B's browser holds (`gravitre:assignment-push-holds:v1:*`,
`gravitre:play-start-holds:v1:*`) are inert after a revert.

## Evidence

- `evidence/verify-fresh-clone.txt`: both parts on `git clone --no-local --single-branch -b front/p13-e53a330`
- `evidence/independence-and-rollback.txt`
- `evidence/part-a/`, `evidence/part-b/{goal-voice,personas,desktop}/`: failing-first (before-fix) runs and after-fix runs
- `evidence/final-head/`: full checks on 5b8828b48
- `ACCEPTANCE-LEDGER.md`: mocked / local rendered / joined / hosted / installed-signed kept apart, mapped to FRONT-001..006 and the six release gates
- `DESKTOP-DISTRIBUTION-MATRIX.md`: updater config checked against source, Windows/macOS matrix, prerequisites

## Owners and next actions

| # | Owner | Next action |
|---|---|---|
| 1 | Algo | Verify and integrate Part A onto 1e750da on its own; then Part B. Report pre-image differences from `check-preimages.sh` if any. |
| 2 | Algo | Capture the joined Goal responses listed in the ledger (Item 2, **BLOCKED**) from one approved run; Front then runs the consumer checks against them unchanged. |
| 3 | Codex (Core), via Algo | Reconcile path out of `outcome_uncertain`; `delivery_block_reason` ignoring `push_status`; the ambiguous 409; a push lost before Core leaves no record; a per-run uncertainty flag in `linkedRecords` if Goals should show it. MSP delegation and federation answers: Front now relies on HTTP status (408/5xx/409 = unconfirmed); confirm that contract. |
| 4 | Human with credentials | Exact-build authenticated matrix (AH) by role on gravitre.app or an approved preview: Plays first-run, MSP client switch + partner access, enterprise federation + billing, Approvals, Goals; Chromium, WebKit, Firefox; desktop and phone; screen reader; Web Vitals. |
| 5 | Release owner | Desktop signing, notarization, macOS audio-input entitlement decision, updater key and plugin decision, test devices, feed update at release, uninstall credential policy (matrix). |
| 6 | Front (me) | After Algo's integration: rerun the full checks on the integrated head; add rendered coverage for the MSP and enterprise panels if Algo wants it before AH. |
