import {collectGitHubEvidence,readDevelopmentBinding} from './github_evidence.mjs';

/**
 * One read-only, evidence-bound snapshot. The existing isolated supervisor supplies
 * its short-lived GitHub App installation token and private append-only writer in
 * memory. This module never mints or stores credentials, runs workflows, alters
 * schedules, or writes the authoritative plan.
 *
 * Call the writer with stable contents and caller-supplied audit timestamp. The
 * writer must implement a durable idempotency/immutability guarantee (e.g.
 * create-if-absent by report digest); the supervisor retains its own slot checkpoint.
 * A stable source allows a report of unavailable CI. An unverifiable or changed
 * development binding does not permit a report to be written.
 */
export async function runEvidenceAudit({
  token,fetchImpl=globalThis.fetch,observedAt=new Date().toISOString(),manifest,reporter,writeReport,
  maxPages,maxDetailRuns
}) {
  if (typeof reporter !== 'function' || typeof writeReport !== 'function')
    throw new TypeError('Reporter and immutable writer are required');
  const first = await readDevelopmentBinding({token,fetchImpl});
  if (first.state !== 'complete')
    return {state:'not_written',reason:'initial_development_binding_unavailable'};
  const evidence = await collectGitHubEvidence({
    token,fetchImpl,developmentSha:first.development_sha,observedAt,maxPages,maxDetailRuns
  });
  const last = await readDevelopmentBinding({token,fetchImpl});
  if (last.state !== 'complete')
    return {state:'not_written',reason:'final_development_binding_unavailable'};
  if (last.development_sha !== first.development_sha || last.tree_sha !== first.tree_sha)
    return {state:'not_written',reason:'development_binding_changed'};

  evidence.development_tree = first.tree_sha;
  let report;
  try { report = await reporter(manifest,evidence); }
  catch { return {state:'not_written',reason:'reporter_rejected_snapshot'}; }
  if (report == null)
    return {state:'not_written',reason:'reporter_returned_no_report'};
  try {
    const receipt=await writeReport(report);
    if (receipt == null || receipt === false)
      return {state:'write_unconfirmed',reason:'writer_returned_no_receipt'};
    return {state:'written',development_sha:first.development_sha,
      development_tree:first.tree_sha,actions_state:evidence.actions.state,receipt};
  } catch {
    // A durable external writer may have succeeded before throwing. Do not
    // assume nothing was written; resolve by content digest/idempotency key.
    return {state:'write_unconfirmed',reason:'writer_failed_or_did_not_acknowledge'};
  }
}
