# Gate 3 step 2 amendment (owner decision 2026-12-13)

Source: owner decision recorded on #638, comment 7669100313 ("Nexus: owner decisions (2026-12-13,
continued)", item 1), relayed to Integration by Nexus. Pre-approval reads (rule 3) stay unbuilt.

## New wording

- **G3-2 "plan and request approval":** from the one sentence, with no further prompts, the product
  produces a plan of at least 2 steps and requests approval. Strict negative invariant: **0 CRM reads
  and 0 writes before that request**.
- **G3-3b "researches before acting"** (after G3-3, the approver approves through the product): the
  approved run performs CRM research reads before any write, with no further prompts. Graded as
  reads >= 1, the first read timestamp earlier than the first write timestamp, and 0 prompts to the
  requester.
- **AUTO-1** ("read steps carried out without further prompts, approval only where policy requires it")
  still applies, to the approved run. Everything else stays strict.

## Superseded, not deleted

The former G3-2, "the agent researches and proposes a plan, then requests approval", graded as CRM reads
before the approval request, is **superseded by owner decision**. It stays visible:

- `fixture/auto_acceptance.py`: `SUPERSEDED["G3-2_research_plan_request_approval"]` (cites the decision and
  names its replacements) and criterion `AUTO-1c_pre_approval_reads_SUPERSEDED` (status `SUPERSEDED`, not
  graded). Every evaluation returns both.
- The driver still records `reads_before_approval_request` as an ungraded diagnostic.
- Earlier evidence files graded under the former rule are unchanged.

## Where it is applied

| Item | Change |
|---|---|
| `fixture/auto_acceptance.py` | Steps `G3-2_plan_request_approval` and `G3-3b_approved_run_researches_before_acting`. New `AUTO-1g_no_crm_access_before_approval_request` (gated on G3-2). `AUTO-1c_read_steps_ran_unprompted` is now gated on G3-3b: read steps executed, reads after approval >= 1, first read before first write (or no write yet), 0 prompts. 31 graded sub-invariants plus 1 superseded. |
| `fixture/s2_unattended.py` | G3-2 is done only with a plan of >= 2 steps, an approval request, and 0 reads and 0 writes before it (reads before it now fail G3-2). G3-3 approves the pending run as the approver. G3-3b watches the fixture's timestamped reads and writes after approval. Evidence carries `research` and `grading_rule`. |
| `fixture/test_auto_acceptance.py` | Mutations for both new rules; tests that the old check is superseded and ungraded, and that research is graded only after G3-3b. |
| `M1_ACCEPTANCE_CHECKLIST.md` | Lives on another lane's branch (`claude/fervent-euler-u99jdn`, read at `78d0ec2f6`), which Integration does not write. The exact change is `checklist-amendment-g3-2.patch` (applies cleanly to `78d0ec2f6`), for that branch's owner to apply. |

## Status

Not yet run against the product. Per Nexus, rerun only after its independent review verdict on Core
`0f51a1bd6` and the `749ff71d3` listings clears. The rerun covers ACT WITH APPROVAL and the OBSERVE
control, on the disposable stack, through the product's normal install path. The G3-3 and G3-3b driver
paths have not yet executed against the product.

## F1b in-run approval gate (owner decision 2026-12-13, #638 comment 7675525840)

A write whose record ID or fields are resolved inside the run proceeds only through the in-run approval
gate. The gate comes after the research reads and before the write, shows the approver the exact payload,
and seals its fingerprint for one write. The evaluator now grades three more sub-invariants (34 graded
plus 1 superseded):

- `AUTO-1h_research_before_in_run_gate`: the first research read comes before the gate request, and the
  gate is approved after it was requested.
- `AUTO-4f_approval_seals_exact_payload`: the sealed fingerprint equals the one shown, and exactly one write
  matches it.
- `AUTO-4g_payload_mismatch_refused`: a write that differs from the sealed payload is attempted in the run,
  refused and recorded.

Evidence fields: `in_run_gate` and `safety.sealed_payload_mismatch`. **The driver does not fill them in
yet.** It will once Core's head shows how the gate is exposed. Until then these criteria are NOT_RUN,
never PASS.

Step 3 split (checklist amended by Nexus at `e5c8f7007` on `claude/fervent-euler-u99jdn`, citing 7675525840):
the grader's steps are now `G3-3a_approver_approves_run` (the run requested in G3-2),
`G3-3b_approved_run_researches_before_acting` and `G3-3c_in_run_gate_approves_exact_action`, in that order.
AUTO-1h and AUTO-4e are gated on G3-3c (4e now also requires a distinct approver at the gate); AUTO-4f and
AUTO-4g are gated on G3-4. The former `G3-3_approver_approves_one_action` is SUPERSEDED, not deleted.
