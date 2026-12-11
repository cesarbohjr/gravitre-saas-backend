// Agent 4 produces evidence, not authoritative Master Plan updates.
// The reporter has no API client, repository write, or secret access.
import { createHash } from "node:crypto";
import { link, lstat, mkdtemp, open, readFile, rm, stat } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { pathToFileURL } from "node:url";

export const GATES = Array.from({ length: 12 }, (_, i) => "QA" + String(i + 1).padStart(2, "0"));
const SHA = /^[0-9a-f]{40}$/;
const PENDING = new Set(["queued", "requested", "pending", "in_progress", "waiting"]);
const NONPASSING = new Set(["failure", "timed_out", "startup_failure", "action_required", "cancelled", "stale"]);
const MAX_BYTES = 8 * 1024 * 1024;
const fullSha = (value) => typeof value === "string" && value.length === 40 && SHA.test(value);
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const safeId = (id) => Number.isSafeInteger(id) && id > 0;
const pick = (value, fields) => Object.fromEntries(fields.filter((key) => Object.hasOwn(value, key)).map((key) => [key, value[key]]));

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (object(value)) return "{" + Object.keys(value).sort().map((key) => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
  return JSON.stringify(value);
}
const sha256 = (value) => createHash("sha256").update(value).digest("hex");
const snapshotAvailable = (evidence, head, tree) =>
  evidence?.development_sha === head && (evidence?.development_tree ?? evidence?.tree_sha) === tree &&
  evidence?.actions?.state === "complete" && Array.isArray(evidence.actions.runs) &&
  evidence.actions.runs.every((run) => object(run) && run.head_sha === head &&
    safeId(run.id) && safeId(run.run_attempt) && safeId(run.workflow_id));

// Supplemental Actions metadata documents supporting work (including unmapped
// workflows) without upgrading any authoritative QA disposition.
const ACTIONS_WEB = "https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs";
const SUPPORT_LIMITS = {runs: 25, jobs_per_run: 40, artifacts_per_run: 20};
const evidenceState = (x) => ["complete", "incomplete", "unavailable"].includes(x) ? x : "unavailable";
const statusWord = (x) => typeof x === "string" && /^[a-z_]{1,50}$/.test(x) ? x : null;
const named = (x) => typeof x === "string" && x.length > 0 && x.length <= 256 &&
  !/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(x) ? x : null;

function retained(items, limit, project) {
  const source = Array.isArray(items) ? items : [];
  const selected = [];
  let omitted = 0;
  for (const item of source) {
    if (selected.length >= limit) { omitted++; continue; }
    const value = project(item);
    if (value) selected.push(value);
    else omitted++;
  }
  return {items: selected, omitted};
}

function supplementaryActions(evidence, head, tree) {
  const detail = {
    qualifying_qa_evidence: false,
    certification_evidence: false,
    development_sha: head, development_tree: tree,
    limits: SUPPORT_LIMITS,
  };
  const exact = evidence?.development_sha === head &&
    (evidence?.development_tree ?? evidence?.tree_sha) === tree;
  const state = exact ? evidenceState(evidence?.actions?.state) : "unavailable";
  if (state === "unavailable" || !Array.isArray(evidence.actions.runs))
    return {...detail, inventory_state: "unavailable", runs: [], omitted_runs: 0};
  const listed = retained(evidence.actions.runs, SUPPORT_LIMITS.runs, (run) => {
    if (!object(run) || run.head_sha !== head || !safeId(run.id) ||
        !safeId(run.workflow_id) || !safeId(run.run_attempt)) return null;
    const url = ACTIONS_WEB + "/" + run.id;
    const path = typeof run.path === "string" && run.path.length <= 260 &&
      /^\.github\/workflows\/[A-Za-z0-9._-]+\.ya?ml$/.test(run.path) ? run.path : null;
    const jobs = retained(run.jobs?.items, SUPPORT_LIMITS.jobs_per_run, (job) => {
      if (!object(job) || !safeId(job.id) || job.run_id !== run.id || job.head_sha !== head ||
          job.run_attempt !== run.run_attempt) return null;
      return {id: job.id, head_sha: head, run_id: run.id, run_attempt: run.run_attempt,
        name: named(job.name), status: statusWord(job.status), conclusion: statusWord(job.conclusion),
        html_url: url + "/job/" + job.id};
    });
    const artifacts = retained(run.artifacts?.items, SUPPORT_LIMITS.artifacts_per_run, (artifact) => {
      if (!object(artifact) || !safeId(artifact.id) || artifact.run_id !== run.id ||
          artifact.head_sha !== head || typeof artifact.expired !== "boolean") return null;
      const attempt = artifact.run_attempt === run.run_attempt ? run.run_attempt : null;
      return {id: artifact.id, name: named(artifact.name), head_sha: head, run_id: run.id,
        html_url: url + "/artifacts/" + artifact.id, expired: artifact.expired, run_attempt: attempt,
        digest: typeof artifact.digest === "string" && /^sha256:[a-f0-9]{64}$/.test(artifact.digest)
          ? artifact.digest : null,
        size_in_bytes: Number.isSafeInteger(artifact.size_in_bytes) && artifact.size_in_bytes >= 0
          ? artifact.size_in_bytes : null,
        content_verified: false, qualifying_qa_evidence: false};
    });
    return {
      id: run.id, head_sha: head, workflow_id: run.workflow_id, run_attempt: run.run_attempt,
      name: named(run.name), path, html_url: url, status: statusWord(run.status), conclusion: statusWord(run.conclusion),
      jobs: {state: evidenceState(run.jobs?.state), ...jobs},
      artifacts: {state: evidenceState(run.artifacts?.state), ...artifacts},
    };
  });
  return {...detail, inventory_state: state, runs: listed.items, omitted_runs: listed.omitted};
}

export function gateResult(gate, contract, evidence, head, tree) {
  const workflowIds = Array.isArray(contract?.workflow_ids) ? contract.workflow_ids : [];
  const detail = { gate, workflow_ids: workflowIds, certified: false };
  const finish = (state, reason, workflowState = state) => ({
    ...detail, workflow_state: workflowState, actions_state: state, reason,
  });
  if (!snapshotAvailable(evidence, head, tree))
    return finish("evidence_unavailable", "Complete exact-commit-and-tree Actions evidence unavailable.");
  if (!workflowIds.length)
    return finish("evidence_unavailable", "No approved workflow mapping in this coverage manifest.");
  const mapped = new Set(workflowIds.map(String));
  const matching = evidence.actions.runs.filter((run) => {
    const path = typeof run.path === "string" ? run.path.split("@", 1)[0] : "";
    return [String(run.workflow_id), path, path.split("/").at(-1)].some((value) => mapped.has(value));
  });
  if (!matching.length) return finish("not_triggered", "Complete exact-head Actions read found no matching run.");
  if (new Set(matching.map((r) => `${r.id}:${r.run_attempt}`)).size !== matching.length)
    return finish("evidence_unavailable", "Conflicting duplicate run-attempt evidence.");
  // Latest matching run, then newest retry. Never carry forward older success.
  const [run] = matching.sort((a, b) => b.id - a.id || b.run_attempt - a.run_attempt);
  detail.run = pick(run, ["id", "run_attempt", "head_sha", "html_url", "status", "conclusion"]);
  if (PENDING.has(run.status)) return finish("pending", "Latest matching run is not complete.");
  if (run.status !== "completed") return finish("evidence_unavailable", "Unrecognized run status.");
  if (NONPASSING.has(run.conclusion)) return finish("failed", `Workflow did not pass: ${run.conclusion}.`);
  if (run.conclusion !== "success") return finish("evidence_unavailable", "Workflow did not report qualifying success.");
  const required = contract.required_jobs;
  if (!Array.isArray(required) || !required.length || run.jobs?.state !== "complete" || !Array.isArray(run.jobs.items))
    return finish("evidence_unavailable", "Required job evidence was not established.", "passed");
  detail.jobs = run.jobs.items.filter((job) => object(job) && required.includes(job.name))
    .map((job) => pick(job, ["id", "name", "status", "conclusion", "html_url"]));
  for (const name of required) {
    const selected = detail.jobs.filter((job) => job.name === name);
    if (selected.length !== 1 || selected[0].status !== "completed" || selected[0].conclusion !== "success")
      return finish("evidence_unavailable", `No successful required job: ${name}.`, "passed");
  }
  for (const name of contract.required_artifacts ?? []) {
    const selected = run.artifacts?.state === "complete" && Array.isArray(run.artifacts.items)
      ? run.artifacts.items.filter((a) => a?.name === name && a.expired === false &&
          a.run_attempt === run.run_attempt && /^sha256:[0-9a-f]{64}$/.test(a.digest)) : [];
    if (selected.length !== 1)
      return finish("evidence_unavailable", `Required exact-attempt artifact missing: ${name}.`, "passed");
    (detail.artifacts ??= []).push(pick(selected[0], ["id", "name", "expired", "digest", "run_attempt"]));
  }
  return finish("passed", "Required current CI metadata present. This is not acceptance or certification.");
}

// Accept reconciler observations only when anchored to the exact report identity
// and to a source already present in that authoritative item's coverage entry.
// These observations are proposed evidence, never acceptance certifications.
function itemObservation(entry, observation, head, tree) {
  if (!object(observation) || observation.development_sha !== head || observation.development_tree !== tree)
    return null;
  const anchored = Array.isArray(entry.source_refs) && Array.isArray(observation.source_refs) &&
    observation.source_refs.length > 0 && observation.source_refs.every((reference) =>
      object(reference) && entry.source_refs.some((r) => object(r) &&
        typeof r.path === "string" && typeof r.ref === "string" && typeof r.sha === "string" &&
        r.path === reference.path && r.ref === reference.ref && r.sha === reference.sha));
  const result = observation.observed_result;
  if (!anchored || !Array.isArray(result) || !result.length ||
      !result.every((x) => typeof x === "string" && x.length > 0 && x.length <= 1500)) return null;
  const strings = (list) => Array.isArray(list)
    ? list.filter((x) => typeof x === "string" && x.length > 0 && x.length <= 1500).slice(0, 20) : [];
  return {
    kind: "reconciler_observation",
    observed_result: result.slice(0, 20),
    source_refs: observation.source_refs.map((r) => pick(r, ["path", "ref", "sha"])),
    proposed_status: ["In Progress", "Blocked", "Failed", "Insufficient Evidence"].includes(observation.proposed_status)
      ? observation.proposed_status : "Insufficient Evidence",
    blockers: strings(observation.blockers),
    corrective_actions: strings(observation.corrective_actions),
  };
}

export function makeReport(manifest, evidence, { head, tree, timestamp } = {
  head: evidence?.development_sha, tree: evidence?.development_tree ?? evidence?.tree_sha, timestamp: evidence?.observed_at,
}) {
  if (!fullSha(head) || !fullSha(tree)) throw new Error("full lowercase Git commit and tree SHAs are required");
  if (typeof timestamp !== "string" || !/^\d{4}-\d\d-\d\dT.*(?:Z|[+-]\d\d:\d\d)$/.test(timestamp) || !Number.isFinite(Date.parse(timestamp)))
    throw new Error("ISO 8601 audit timestamp with timezone required");
  if (!object(manifest) || !Array.isArray(manifest.items)) throw new Error("invalid coverage manifest");
  if (manifest.development_sha && manifest.development_sha !== head) throw new Error("coverage manifest exact-head mismatch");
  const map = manifest.gates ?? {};
  if (!object(map) || Object.keys(map).some((gate) => !GATES.includes(gate))) throw new Error("unknown QA gate");
  const gates = Object.fromEntries(GATES.map((key) => [key, gateResult(key, map[key], evidence, head, tree)]));
  const seen = new Set();
  const rows = manifest.items.map((item) => {
    const ident = item.id;
    if (typeof ident !== "string" || !ident.trim() || seen.has(ident)) throw new Error("missing or duplicate item ID");
    seen.add(ident);
    const source = item.source_ref ?? item.source_refs;
    if (!source || (Array.isArray(source) && !source.length) || !item.requirement)
      throw new Error(`missing authoritative scope for ${ident}`);
    const criteria = Array.isArray(item.acceptance_criteria) ? item.acceptance_criteria : [];
    const criteriaKnown = criteria.length > 0;
    const applicable = item.qa_gates ?? (GATES.includes(ident) ? [ident] : []);
    if (!Array.isArray(applicable) || applicable.some((g) => !Object.hasOwn(gates, g))) throw new Error(`unknown QA gate for ${ident}`);
    const proof = applicable.map((g) => gates[g]);
    const states = new Set(proof.map((g) => g.actions_state));
    const observation = evidence?.development_sha === head &&
      (evidence?.development_tree ?? evidence?.tree_sha) === tree && Object.hasOwn(evidence?.item_observations ?? {}, ident)
      ? itemObservation(item, evidence.item_observations[ident], head, tree) : null;
    const blockers = [...(Array.isArray(item.blockers) ? item.blockers : []), ...(observation?.blockers ?? [])];
    const eligible = typeof item.eligible === "boolean" ? item.eligible : null;
    const status = eligible === false ? "Not Yet Eligible" : !criteriaKnown ? "Insufficient Evidence" : states.has("failed") ? "Failed"
      : blockers.length ? "Blocked" : states.has("pending") ? "In Progress" :
        observation?.proposed_status ?? "Insufficient Evidence";
    return {
      item_id: ident, requirement: item.requirement, authoritative_source: source, owner: item.owner ?? null,
      development_sha: head, development_tree: tree, timestamp,
      acceptance_criteria: criteria, criteria_available: criteriaKnown, verification_method: item.verification_method ?? null,
      observed_result: proof.length || observation ? [
        ...proof.map((g) => `${g.gate}: ${g.actions_state}`), ...(observation?.observed_result ?? []),
      ] : ["No approved QA mapping or independent acceptance evidence supplied."],
      evidence_sources: [...proof, ...(observation ? [{ kind: observation.kind, source_refs: observation.source_refs }] : [])],
      proposed_status: status, eligible, blockers,
      corrective_actions: [...(item.corrective_actions ?? []), ...(observation?.corrective_actions ?? [])],
      not_certified_reason: eligible === false ? "The authoritative manifest does not yet qualify this item for verification."
        : criteriaKnown ? "Independent acceptance has not been verified. CI alone is insufficient."
          : "Original acceptance criteria have not been recovered.",
    };
  });
  return {
    schema_version: 1, timestamp, development_sha: head, development_tree: tree,
    manifest_sha256: sha256(canonical(manifest)), manifest_sources: manifest.sources ?? [],
    qa_gates: gates, items: rows,
    supplemental_actions: supplementaryActions(evidence, head, tree),
    coverage: {
      requirements_in_manifest: rows.length,
      evaluated: rows.length,
      examined: rows.filter((r) => r.evidence_sources.some((e) => e.kind === "reconciler_observation" ||
        (e.gate && (e.run || e.actions_state === "not_triggered")))).length,
      verified: 0, blocked: rows.filter((r) => r.proposed_status === "Blocked").length,
      lacking_evidence: rows.filter((r) => r.proposed_status === "Insufficient Evidence").length,
      eligible_lacking_evidence: rows.filter((r) => r.eligible === true && r.proposed_status === "Insufficient Evidence").length,
      not_yet_eligible: rows.filter((r) => r.proposed_status === "Not Yet Eligible").length,
      eligibility_not_assessed: rows.filter((r) => r.eligible === null).length,
      failed: rows.filter((r) => r.proposed_status === "Failed").length,
      in_progress: rows.filter((r) => r.proposed_status === "In Progress").length,
      authoritative_denominator_verified: false, coverage_percent: null,
    },
    preview_checks_counted_as_qa: 0,
    actions_inventory: snapshotAvailable(evidence, head, tree) ? "available" : "unavailable",
  };
}

export async function writeImmutable(directory, payload) {
  if (!(await lstat(directory)).isDirectory()) throw new Error("output directory must exist and not be a symlink");
  const bytes = Buffer.from(canonical(payload) + "\n");
  const target = join(directory, sha256(bytes) + ".json");
  const temp = await mkdtemp(join(directory, ".agent4-"));
  try {
    const file = join(temp, "report");
    const fh = await open(file, "wx", 0o600);
    try {
      await fh.writeFile(bytes);
      await fh.chmod(0o444);
      await fh.sync();
    } finally {
      await fh.close();
    }
    try {
      await link(file, target);
    } catch (error) {
      if (error.code !== "EEXIST") throw error;
      if (!(await lstat(target)).isFile() || !(await readFile(target)).equals(bytes))
        throw new Error("immutable report conflict");
    }
    return target;
  } finally {
    await rm(temp, { recursive: true });
  }
}

async function boundedJson(file) {
  const meta = await stat(file);
  if (!meta.isFile() || meta.size > MAX_BYTES) throw new Error("invalid or oversized JSON input");
  const data = await readFile(file);
  if (data.length > MAX_BYTES) throw new Error("oversized JSON input");
  return JSON.parse(data.toString("utf8"));
}

async function main() {
  const keys = ["manifest", "evidence", "output-dir", "head", "tree", "timestamp"];
  const { values } = parseArgs({ options: Object.fromEntries(keys.map((key) => [key, { type: "string" }])) });
  if (keys.some((key) => !values[key])) throw new Error(`required: ${keys.map((key) => "--" + key).join(" ")}`);
  const [manifest, evidence] = await Promise.all([boundedJson(values.manifest), boundedJson(values.evidence)]);
  const payload = makeReport(manifest, evidence, values);
  console.log(await writeImmutable(values["output-dir"], payload));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => { console.error(error.message); process.exitCode = 1; });
}
