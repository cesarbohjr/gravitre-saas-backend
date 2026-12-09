# Common-source parity: 00f2f0e (Front owner, independent replay)

2026-12-08 UTC. Read-only verification in a disposable repository. The candidate was not modified, and nothing was pushed, deployed or run against live services.

**Result: PASS.**

| Check | Result |
|---|---|
| ZIP | `gravitre-core-review-00f2f0e.zip`, 488,471 bytes, sha256 `d3db049c6ce2918e5a1170bd13f0542b1575eb6b3c482cb06c634b8ab01d2b9e`, matches the ledger |
| Inner `SHA256SUMS` | 12 of 12 OK. The bundle (`9870aa7b…a49f7`), the ordered list (`efec7c44…71eb`) and the file manifest (`9994ae12…fa78a93`) match the ledger |
| Prerequisite | `26d0c76f7bac194ecf0fc8325172ce311cc10fba`, fetched from public GitHub at depth 1 |
| Bundle | `git bundle verify` OK. It has one head, `HEAD` at `00f2f0e…` |
| Reconstructed HEAD | `00f2f0e00aae9228bfaae2d019d359a379e2891a` |
| Reconstructed tree | `98ddafe9368ae7d8544bc801fd906cd26c59867e` |
| Commit order | 91 commits in `26d0c76..HEAD`. `git rev-list --reverse` is byte-identical to `ordered-commits.txt`. No merge commits |
| File hashes | 240 of 240 OK. The manifest lists exactly the changed paths: 240 changed, 0 deleted |
| Worktree | Clean, nothing in `git status --porcelain` |

The replay instructions were read before running. They are plain `git` and `sha256sum` commands. Hooks were disabled with `core.hooksPath=/dev/null`, and no script from the package was executed.

## Relation to the Front delivery

- `4ae2a4bb` is an ancestor of `00f2f0e`, 17 commits back.
- Front delivery commits 1–3 are already in `00f2f0e`, with patch-identical content (stable patch-id):

  | Front delivery | In `00f2f0e` |
  |---|---|
  | `6d127ae04` | `9b852d8` |
  | `018dff4d5` | `3ffe600` |
  | `435365902` | `fee2a2b` |

- No commit after `fee2a2b` changes `apps/web` or `apps/desktop`.
- Front delivery commits 4–13 (head `6934f6a49`) are not in `00f2f0e`. As an apply check only, the 10 patches applied cleanly with `git am --3way` on a throwaway worktree at `00f2f0e`. The result was tree `3a497c77b1c2f9cda2b1fe990557feb68dbf3d5b`. The worktree was then discarded. This is not an integration.

## Access blockers and gaps

- **`00f2f0e` isn't on GitHub.** That is expected; the source exists only in the package.
- **The Executive Command Centre link** (chatgpt.com) can't be reached from this session. It isn't needed for parity.
- **Master Plan.** I read the in-tree `docs/delivery/GRAVITRE_MASTER_PLAN.md` at `00f2f0e` (sha256 `4017b537…37cb8`). I did not re-read it on the live `feat/master-qa-tranche27-orchestration` head.
- **Package evidence I did not reproduce:**
  - the 17 focused checks (`core-verified.log` reports 17 passed);
  - the disposable PostgreSQL runs.
- **Core contracts the Front still needs:**
  - **CR-7** now accepts `Idempotency-Key` and reports `existing_execution`. That covers Goal execution only.
  - Evidence play starts (`…/play-runs`) and approval decisions still have no idempotency key, and their 409 responses don't return the existing ids.
