import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtemp, mkdir, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { GATES, makeReport } from "./report.mjs";

const HEAD = "a".repeat(40), TREE = "b".repeat(40), AT = "2026-12-11T01:00:00Z";
const options = { head: HEAD, tree: TREE, timestamp: AT };
const sources = [{ path: "authority.md", ref: "c".repeat(40), sha: "d".repeat(40) }];
const requirement = { requirement: "Core exact-evidence acceptance", source_refs: sources, acceptance_criteria: ["Scoped result"] };
const manifest = {
  development_sha: HEAD, sources,
  gates: { QA01: { workflow_ids: [5], required_jobs: ["acceptance"], required_artifacts: ["report"] } },
  items: [{ id: "QA01", ...requirement }, { id: "CR-3", ...requirement }, { id: "FRONT-007", ...requirement, eligible: false }],
};
const run = {
  id: 100, run_attempt: 1, workflow_id: 5, head_sha: HEAD, path: ".github/workflows/qa-01-core.yml",
  status: "completed", conclusion: "success",
  jobs: { state: "complete", items: [{ id: 10, name: "acceptance", status: "completed", conclusion: "success" }] },
  artifacts: { state: "complete", items: [{ id: 20, name: "report", expired: false, run_attempt: 1, digest: "sha256:" + "e".repeat(64) }] },
};
const snapshot = (runs = []) => ({
  development_sha: HEAD, development_tree: TREE, observed_at: AT, actions: { state: "complete", runs },
  checks: { state: "complete", items: [{ name: "Vercel Preview Comments", conclusion: "success" }] },
});
const observed = (evidence, map = manifest) => makeReport(map, evidence, options);
const state = (evidence) => observed(evidence).qa_gates.QA01.actions_state;

test("empty exact inventory differs from unavailable/incomplete", () => {
  assert.equal(state(snapshot()), "not_triggered");
  assert.equal(state({ ...snapshot(), actions: { state: "unavailable", runs: [] } }), "evidence_unavailable");
  assert.equal(state({ ...snapshot(), actions: { state: "incomplete", runs: [] } }), "evidence_unavailable");
});
test("exact commit and tree, valid attempt and fresh manifest required", () => {
  assert.equal(state(snapshot([{ ...run, head_sha: "f".repeat(40) }])), "evidence_unavailable");
  assert.equal(state({ ...snapshot([run]), development_tree: "f".repeat(40) }), "evidence_unavailable");
  assert.equal(state(snapshot([{ ...run, run_attempt: 0 }])), "evidence_unavailable");
  assert.throws(() => observed(snapshot(), { ...manifest, development_sha: "f".repeat(40) }), /mismatch/);
  assert.throws(() => makeReport(manifest, snapshot(), { ...options, tree: "b" }), /full lowercase/);
});
test("latest attempt not stale green; duplicate evidence fails closed", () => {
  assert.equal(state(snapshot([run, { ...run, run_attempt: 2, status: "queued" }])), "pending");
  assert.equal(state(snapshot([run, { ...run, id: 101, conclusion: "failure" }])), "failed");
  assert.equal(state(snapshot([run, run])), "evidence_unavailable");
});
test("workflow winner is not gate pass without required job and exact-attempt artifact", () => {
  assert.equal(state(snapshot([run])), "passed");
  for (const alternate of [{ jobs: { state: "unavailable" } }, { artifacts: { state: "incomplete" } }, { run_attempt: 2 }]) {
    const x = observed(snapshot([{ ...run, ...alternate }])).qa_gates.QA01;
    assert.equal(x.workflow_state, "passed");
    assert.equal(x.actions_state, "evidence_unavailable");
  }
});
test("gate mappings accept canonical workflow filename", () => {
  const map = structuredClone(manifest);
  map.gates.QA01.workflow_ids = ["qa-01-core.yml"];
  assert.equal(observed(snapshot([run]), map).qa_gates.QA01.actions_state, "passed");
});
test("all 12 gates retained and provider checks never certify; no invented denominator", () => {
  const x = observed(snapshot([run]));
  assert.deepEqual(Object.keys(x.qa_gates), GATES);
  assert.equal(x.preview_checks_counted_as_qa, 0);
  assert.equal(x.coverage.coverage_percent, null);
  assert.equal(x.coverage.not_yet_eligible, 1);
  assert.equal(x.coverage.examined, 1);
  assert.equal(x.coverage.evaluated, 3);
  assert.equal(x.items[0].proposed_status, "Insufficient Evidence");
  assert.ok(Object.values(x.qa_gates).every((g) => g.certified === false));
});
test("explicitly not eligible is distinct from insufficient evidence and unknown eligibility", () => {
  const items = [
    { ...manifest.items[0], eligible: true },
    { ...manifest.items[1] },
    { ...manifest.items[2], qa_gates: ["QA01"], acceptance_criteria: [] },
  ];
  const x = observed(snapshot([{ ...run, conclusion: "failure" }]), { ...manifest, items });
  assert.deepEqual(x.items.map((item) => item.eligible), [true, null, false]);
  assert.deepEqual(x.items.map((item) => item.proposed_status), ["Failed", "Insufficient Evidence", "Not Yet Eligible"]);
  assert.equal(x.coverage.not_yet_eligible, 1);
  assert.equal(x.coverage.eligibility_not_assessed, 1);
  assert.equal(x.coverage.lacking_evidence, 1);
  assert.equal(x.coverage.eligible_lacking_evidence, 0);

  const noRuns = observed(snapshot(), { ...manifest, items });
  assert.equal(noRuns.coverage.eligible_lacking_evidence, 1);
  assert.equal(noRuns.coverage.lacking_evidence, 2);
  assert.equal(noRuns.coverage.not_yet_eligible, 1);
  assert.equal(noRuns.coverage.verified, 0);
});
test("observations accepted only with exact identity and manifest provenance; text cannot verify", () => {
  const view = {
    development_sha: HEAD, development_tree: TREE, source_refs: sources,
    observed_result: ["Private synthetic receipt only"], proposed_status: "Verified",
  };
  const one = (o) => observed({ ...snapshot(), item_observations: { "CR-3": o } }).items[1];
  assert.deepEqual(one(view).observed_result, ["Private synthetic receipt only"]);
  assert.equal(one(view).proposed_status, "Insufficient Evidence");
  assert.equal(one({ ...view, proposed_status: "In Progress" }).proposed_status, "In Progress");
  assert.equal(one({ ...view, development_tree: "f".repeat(40) }).evidence_sources.length, 0);
  assert.equal(one({ ...view, source_refs: [{ ...sources[0], path: "invented" }] }).evidence_sources.length, 0);
});
test("missing original criteria never become verified or hide a known item", () => {
  const row = { id: "M2", ...requirement, acceptance_criteria: [] };
  const x = observed(snapshot(), { ...manifest, items: [row] }).items[0];
  assert.equal(x.item_id, "M2");
  assert.equal(x.criteria_available, false);
  assert.equal(x.proposed_status, "Insufficient Evidence");
});
test("duplicate stable requirement IDs demand reconciliation", () => {
  assert.throws(() => observed(snapshot(), { ...manifest, items: [manifest.items[0], manifest.items[0]] }), /duplicate/);
});
test("unmapped passing supporting workflows preserve only exact supplemental metadata", () => {
  const support = {
    ...run, id: 150, workflow_id: 55, path: ".github/workflows/support.yml",
    name: "Runner qualification", html_url: "https://invalid.example/secret",
    raw_log: "sensitive text",
    jobs: { state: "complete", items: [
      {...run.jobs.items[0], run_id: 150, run_attempt: 1, head_sha: HEAD, raw_log: "sensitive text"},
      {...run.jobs.items[0], id: 12, run_id: 150, run_attempt: 2, head_sha: HEAD},
    ] },
    artifacts: { state: "complete", items: [
      {...run.artifacts.items[0], run_id: 150, run_attempt: undefined, head_sha: HEAD,
        content_verified: true, size_in_bytes: 300, download_url: "https://invalid.example/secret"},
      {...run.artifacts.items[0], id: 21, run_id: 150, head_sha: "f".repeat(40)},
    ] },
  };
  const x = observed(snapshot([support]));
  assert.equal(x.qa_gates.QA01.actions_state, "not_triggered");
  assert.equal(x.coverage.verified, 0);
  const s = x.supplemental_actions;
  assert.equal(s.qualifying_qa_evidence, false);
  assert.equal(s.certification_evidence, false);
  assert.equal(s.runs[0].html_url, "https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/150");
  assert.equal(s.runs[0].conclusion, "success");
  assert.deepEqual(s.runs[0].jobs.items.map((j) => j.id), [10]);
  assert.equal(s.runs[0].jobs.omitted, 1);
  assert.deepEqual(s.runs[0].artifacts.items.map((a) => a.id), [20]);
  assert.equal(s.runs[0].artifacts.items[0].digest, run.artifacts.items[0].digest);
  assert.equal(s.runs[0].artifacts.items[0].run_attempt, null);
  assert.equal(s.runs[0].artifacts.items[0].content_verified, false);
  assert.doesNotMatch(JSON.stringify(s), /invalid.example|sensitive text|download_url/);
});

test("supplemental evidence is bounded and withheld on wrong tree", () => {
  const r = Array.from({length: 40}, (_, i) => ({ ...run, id: 100+i }));
  const s = observed(snapshot(r)).supplemental_actions;
  assert.equal(s.runs.length, 25);
  assert.equal(s.omitted_runs, 15);
  const wrong = observed({ ...snapshot(r), development_tree: "f".repeat(40) }).supplemental_actions;
  assert.equal(wrong.inventory_state, "unavailable");
  assert.deepEqual(wrong.runs, []);
});

test("actual offline CLI atomically creates one immutable report across duplicate reads", async () => {
  const dir = await mkdtemp(join(tmpdir(), "qa-agent4-test-"));
  try {
    const m = join(dir, "manifest.json"), e = join(dir, "snapshot.json"), out = join(dir, "reports");
    await Promise.all([writeFile(m, JSON.stringify(manifest)), writeFile(e, JSON.stringify(snapshot([run]))), mkdir(out)]);
    const args = [fileURLToPath(new URL("report.mjs", import.meta.url)), "--manifest", m, "--evidence", e,
      "--output-dir", out, "--head", HEAD, "--tree", TREE, "--timestamp", AT];
    const exec = () => execFileSync(process.execPath, args, { encoding: "utf8" }).trim();
    const first = exec();
    assert.equal(first, exec());
    const files = await readdir(out);
    assert.equal(files.length, 1);
    assert.equal((await stat(first)).mode & 0o777, 0o444);
    assert.equal(files[0], createHash("sha256").update(await readFile(first)).digest("hex") + ".json");
  } finally { await rm(dir, { recursive: true }); }
});
