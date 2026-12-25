# Nexus independent Acceptance witness handoff

This is the manual, synthetic rehearsal, not the blinded comparison and not M1 certification. The operator-driven hosted rehearsal already passed on `29b0dc8544d1850de0ceaa78e62fdd6844411106` ([run 51671128375](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/51671128375)). Do not repeat it to demonstrate reviewer availability.

## Before reserving a session

1. Confirm the designated reviewer can operate the pinned client independently and will be available for both checkpoints. Confirm they can inspect the original application response and the matching read-only PostgreSQL record from the same synthetic session.
2. Provision only an Acceptance Viewer for the isolated synthetic workspace via the approved QA onboarding path. Verify the exact authenticated subject has one active Viewer membership and no owner/admin access. Do not use normal signup that creates an Owner, reuse the removed dummy, or share credentials. The reviewer signs in on their own device; the sandbox is a relay, not a sign-in page.
3. With the required approval, allocate one disposable route and pin one development run, explicit session, synthetic workspace, and distinct reviewer/operator/custodian identities. Match the reviewer UUID to the actual Auth subject. For manual mode use the restored workspace marker and omit `dummy_trigger_sha256`. Never enable dummy driving or alter the signup trigger as part of the review session.
4. Confirm the pinned worker actually completed its authenticated relay handshake before telling the reviewer to start. A worker launch line, a public health response, or the pre-join readiness route changing to 404 is not proof. Use a verified sandbox-local join signal or another validated positive observation that does not read evidence or act for the reviewer. Reserve only when the reviewer is ready; the native checkpoint window is about five minutes.

## Witness and close

- The reviewer operates `scripts/ci/nexus_qa_ingress/review_sandbox.py` from their own terminal against the exact reserved session and hostname. Supply the short-lived Acceptance token only at the client's concealed local prompt, never in a command argument, URL, chat, email, or log.
- At each checkpoint the reviewer inspects the original application response and matching SQL record from the same session before independently acknowledging or refusing. The operator does not inspect or acknowledge on their behalf. Stop on an identity mismatch, substitution, refusal, missed checkpoint, or interrupted session; do not continue into scoring.
- Record exact commit, tree, job, reviewer disposition, and cleanup. Destroy the sandbox, confirm QA is unchanged, and revoke temporary access under the approved cleanup scope. A successful manual rehearsal still does not authorize a blinded cohort or certify M1.

The disposable launcher prints a sandbox-local marker path. Read it only from the authorized sandbox operator session; match its full `run:commit` value to the pinned run before calling the reviewer in. The file appears only after authenticated WebSocket acceptance and is removed as the handler ends. Treat it as a one-time handshake observation, not proof of ongoing connectivity or a checkpoint verdict.
