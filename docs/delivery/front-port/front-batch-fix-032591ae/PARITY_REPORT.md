# Front review of joined batch 032591ae

2026-12-08 UTC. Front owner: Claude. Integration authority: Algo.

The replay ran in a disposable repository with Git hooks and fsckObjects on. No package scripts were run. Nothing was pushed, deployed or migrated. No customer data, live provider, signing or production learning was involved.

## 1. Source parity: PASS

| Check | Result |
|---|---|
| ZIP `gravitre-joined-batch-032591ae.zip` | 33,785 bytes, SHA-256 `c49d28424c722af15c5d63cc0c38e540fb701c8b62483c7fc269296d4d8e5533` |
| Inner `SHA256SUMS` | 9 of 9 OK |
| Base | `eae511046` (tree `222044de…`), already held |
| Rebuilt commit | `032591ae920196a77c26b2561c646636d051c00e` |
| Rebuilt tree | `568b7f5b2c99c5961e2e4b7a5ec5659a00624384` |
| Delta | 3 commits, byte-identical to the manifest: `7dc892720` → `c091a6306` → `032591ae` |
| Commit order | 108 commits, identical to `ordered-all-commits.txt`. No merges. |
| File hashes | 311 of 311 OK. The manifest lists exactly the changed paths; none deleted. Worktree clean. |
| Front correction | `7dc892720` is unchanged; its tree is `497afc5a…`, the same as my delivery |
| Core images | `enterprise.py` and `test_enterprise_command_center_admin.py` match `core-file-images.txt` |

`c091a6306` (Algo, Nexus `evidence_contradiction_service` and its test) and `032591ae` (Core, enterprise admin checks) change nothing under `apps/`.

## 2. Functional acceptance: local checks PASS, with one Front correction

`032591ae` makes three enterprise write routes admin-only (`Depends(require_admin)`): scan, dismiss and snapshot. This closes the Core gap reported earlier. Here is how each Front caller handles it:

| Caller | Who sees it | Result |
|---|---|---|
| `components/settings/enterprise-command-center.tsx` | Settings > Enterprise. The page is admin-only. | OK. Each refused write shows an error toast ("Could not …"). Nothing is retried or reported as successful. |
| `components/enterprise/cs-dashboard-tab.tsx` | Not mounted on any route | No runtime exposure |
| `components/connectors/connector-recommendations.tsx` | Connectors page, for **every member** | **Defect** (see below) |

**Defect (Front).** The Connectors page showed every member a Dismiss control on recommended connectors. When a member clicked it:
- the card was removed straight away;
- Core then refused the request with 403;
- the card came back with no explanation.

This offered an action that Core now refuses, and the refusal was not shown.

**Correction.** One commit:
- **Base:** `032591ae920196a77c26b2561c646636d051c00e` (tree `568b7f5b…`).
- **Head:** `95f9058333ac0711038be4449b1a7fd3866f8a32`.
- **Tree:** `08bf149c2f724cd5d13211fb7c459b2cca7ca9ed`.
- **Files:** 3, all under `apps/web`.
- **Behaviour:**
  - `ConnectorRecommendations` has a new `canDismiss` prop, which defaults to false.
  - The Connectors page passes its existing server-confirmed `isAdmin` from `useOrgAdmin`, so the Front adds no new authority.
  - Without `canDismiss`, no Dismiss control is shown.
  - If Core refuses a dismiss, the card returns and the toast says "Could not dismiss the recommendation".
  - Nothing is retried, and Core stays the authority.
- **Tests:** `__tests__/connectors/connector-recommendations-dismiss.test.tsx`, 3 tests. 2 of them fail on `032591ae`; all 3 pass on the correction.

| File | Before (sha256) | After (sha256) |
|---|---|---|
| `apps/web/components/connectors/connector-recommendations.tsx` | `31969c99…895b` | `5c5eddae…dd03` |
| `apps/web/app/(app)/connectors/page.tsx` | `613366ea…97ae2` | `df4c9912…f9b` |
| `apps/web/__tests__/connectors/connector-recommendations-dismiss.test.tsx` | absent | `15246bfa…d96` |

The full hashes are in `files.sha256`.

**Test results.** The apps in `032591ae` are byte-identical to `7dc892720`, so the "before" column comes from that run.

| Run | Before (`032591ae`) | After (`95f905833`) |
|---|---|---|
| Web typecheck | 0 errors | 0 errors |
| Web Vitest, full | 2,318 passed, 4 skipped | 2,321 passed, 4 skipped (356 files passed, 3 skipped) |
| Web ESLint, changed files | — | 0 errors. 3 old warnings in `connectors/page.tsx`, none on the changed line. |
| Desktop typecheck | 0 errors | 0 errors |
| Desktop Vitest | 43 passed | 43 passed |
| Desktop node tests | 5 passed | 5 passed |
| Rust `cargo test --lib links` | 4 passed | 4 passed |

## 3. Notes for Algo (no Front change made)

- **Platform admins.** Settings > Enterprise is also visible to platform admins who are not org admins (`canSee = showAdmin || isPlatformAdmin`). If `require_admin` means org admin only, their scan, dismiss and snapshot requests now get 403 and show the error toast. This is honest, but the controls are still on screen. Please confirm whether platform admins should pass `require_admin`. If they should not, the Front can hide those three controls for them.
- **Public docs.** `content/docs/public/guides/how-to/enterprise.mdx` shows curl calls to `scan` and `snapshot` without saying that an admin is required.

## 4. Not run (not claimed as passing)

- Authenticated UI on gravitre.app with real roles.
- Plays production acceptance.
- The built desktop app on Windows or macOS.
- Signed packaging (not authorized).
- A rendered browser check of this correction (unit tests only).
- The Core pytest for `test_enterprise_command_center_admin.py`. It is Core-owned; I checked its hash only.

## 5. Can the Front lane continue?

Yes, on `032591ae` plus `95f905833`. The billing correction `7dc892720` is already included in the batch. Release still depends on the items in section 4.
