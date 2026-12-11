# Claude Front: how assignments in #638 reach Front

This covers what is configured, what has been verified, and what is not automatic yet.

## What is configured

| Piece | Where | What it does |
|---|---|---|
| Intake detector | `scripts/front/front_intake.py scan` | Read-only. Reports Front directives in #638 that haven't been acknowledged yet, or were edited after acknowledgment. Also reports a change in the `development` SHA, new `development` CI failures, other new comments that mention Front, Web, Desktop, Voice, Nexus or Core interfaces, and a change to the Master Plan blob on `feat/master-qa-tranche27-orchestration`. |
| Durable state | One comment on #638 marked `<!-- front-execution-state v1 -->`, edited in place with `front_intake.py state-put FILE` | Records which directives were acknowledged (id and `updated_at`), the last comment and CI run reviewed, the `development` SHA, the Master Plan blob, the active task, blockers, the last verified commit, test evidence and the next task. Any session can pick up from it. |
| Execution | A Claude Code scheduled task, "Front intake: issue 638 directives", runs hourly at :29 into the Front session | Each run is a full Claude turn. It runs the scan. For a new or edited directive, it posts one `Front ACK: <development SHA>` (never twice for an unchanged directive). It then executes work: the newest acknowledged requirement, otherwise the state's next task, otherwise the highest-priority unblocked Front task. It pushes verified changes to `development`, posts a report, and always updates the state. When nothing new was acknowledged and nothing was produced, it posts nothing. |

### What counts as a directive

The detector treats a comment as a directive when its first line names Claude Front (e.g. `### Claude Front · ...`).

It skips Front's own posts. Those carry `<!-- front-authored -->` or open with `Front ACK:` or `Front report`.

### Authority and state ownership (directives 7612640353 and 7613211829)

The intake runs in one of two modes, reported as `mode` with a `mode_reason`:

- **enforced**: only when the committed policy `scripts/front/front_intake_policy.json` is valid, the pinned state
  record (comment id `7612100843`) exists, carries the state marker and is written by the pinned owner id, and the run
  is authenticated as that owner (`gh api user` id).
- **informational**: in every other case. Every directive is listed under `unverified_directives`; nothing is
  pending, nothing is acknowledged or executed, and `state-put` refuses to write.

In enforced mode a directive is acted on only when its author's **immutable GitHub user id** is in
`authorized_senders` and GitHub still reports `write`, `maintain` or `admin` on the repository. Logins are labels
only: a renamed account keeps its authority, and a login taken over by another account gains none. Any other
comment carrying the state marker, including an older one by the owner, is listed under `state_impostors` and never
read. `state-put` only edits the pinned record in place and never creates one. Changing who may direct Front is a
reviewed commit to the policy file.

Tests use offline fixtures only (`gh` replaced, no live issue input):
`python3 -m unittest scripts/front/test_front_intake.py`.

## What is verified

- On 2026-12-11, the scan found two unacknowledged directives, 7611021975 and 7611678942. Front acknowledged them in #issuecomment-7612097810 and recorded them in the state comment #issuecomment-7612100843.
- A rescan then reported nothing pending, so the same directive is not acknowledged twice.
- The scheduled task was fired once by hand to confirm that it starts a Claude turn in the Front session. The result is in that session's report on #638.

## Limits, stated plainly

- **Not instant.** GitHub can't start this Claude session directly. Every comment on #638 comes from the same account, and this environment has no GitHub webhook receiver. A directive is picked up within about an hour, by the next scheduled run.
- **A truly event-driven trigger** would need a GitHub Actions workflow on `issue_comment` that runs Claude Code in CI (for example with `anthropics/claude-code-action`). That needs an Anthropic API key stored as a repository secret, plus a decision on what that job may push. The 12 QA gates and the secrets are not Front's to change, so this needs the founder's authorization. It has not been set up.
- **Tied to one session.** The scheduled task fires into the Front session. If that session is archived, the task stops firing. A new session can recreate the task and resume from the state comment.
- **Human gates stay human.** Signed or installed Desktop builds, real-user and role-specific sessions, and MSP browser-to-database acceptance stay open until a person or the named owner runs them. Automation never marks them as passed.
