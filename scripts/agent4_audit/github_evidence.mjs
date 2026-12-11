export const REPOSITORY = 'cesarbohjr/gravitre-saas-backend';
const origin = 'https://api.github.com';
const api = '/repos/' + REPOSITORY;
const web = 'https://github.com/' + REPOSITORY;
const sha = /^[a-f0-9]{40}$/;
const numeric = x => Number.isSafeInteger(x) && x > 0;
const count = x => Number.isSafeInteger(x) && x >= 0;
const word = x => typeof x === 'string' && /^[a-z_]{1,50}$/.test(x);
const name = x => typeof x === 'string' && x.length > 0 && x.length <= 256 && !/[\x00-\x1f\x7f]/.test(x);
const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
const timestamp = x => typeof x === 'string' && /^\d{4}-\d\d-\d\dT[0-9:.]+Z$/.test(x) && Number.isFinite(Date.parse(x));
const available = (items = []) => ({state:'complete',items});
const failure = (className, items = []) => ({state:items.length ? 'incomplete' : 'unavailable',reason:className,items});
function observationStatus(x) {
  return word(x.status) && (x.conclusion === null || (word(x.conclusion) && x.status === 'completed'));
}
function runRecord(x, expected) {
  if (!object(x) || !numeric(x.id) || !numeric(x.workflow_id) || !numeric(x.run_attempt) || x.head_sha !== expected ||
      (x.repository && x.repository.full_name !== REPOSITORY) ||
      !name(x.name) || !observationStatus(x) ||
      typeof x.path !== 'string' || !/^\.github\/workflows\/[A-Za-z0-9._-]+\.ya?ml$/.test(x.path)) throw Error();
  return {id:x.id, workflow_id:x.workflow_id, run_attempt:x.run_attempt, path:x.path, name:x.name, head_sha:expected,
    status:x.status, conclusion:x.conclusion, html_url:web+'/actions/runs/'+x.id};
}
function jobRecord(x, run) {
  if (!object(x) || !numeric(x.id) || x.run_id !== run.id || x.head_sha !== run.head_sha ||
      (x.run_attempt !== undefined && x.run_attempt !== run.run_attempt) ||
      !name(x.name) || !observationStatus(x)) throw Error();
  return {id:x.id, run_id:run.id, run_attempt:run.run_attempt, head_sha:run.head_sha, name:x.name, status:x.status,
    conclusion:x.conclusion, html_url:web+'/actions/runs/'+run.id+'/job/'+x.id};
}
function artifactRecord(x, run) {
  if (!object(x) || !numeric(x.id) || !name(x.name) || typeof x.expired !== 'boolean' ||
      !count(x.size_in_bytes) || (x.workflow_run &&
      (x.workflow_run.id !== run.id || x.workflow_run.head_sha !== run.head_sha))) throw Error();
  const v = {id:x.id,run_id:run.id,head_sha:run.head_sha,name:x.name,expired:x.expired,size_in_bytes:x.size_in_bytes,
    content_verified:false,html_url:web+'/actions/runs/'+run.id+'/artifacts/'+x.id};
  if (typeof x.digest === 'string' && /^sha256:[a-f0-9]{64}$/.test(x.digest)) v.digest = x.digest;
  return v;
}
function checkRecord(x, expected) {
  if (!object(x) || !numeric(x.id) || x.head_sha !== expected || !name(x.name) ||
      !object(x.app) || !name(x.app.slug) || !observationStatus(x)) throw Error();
  return {id:x.id, head_sha:expected, name:x.name, app_slug:x.app.slug, status:x.status,
    conclusion:x.conclusion, engineering_qa_evidence:false};
}
/** GET-only API adapter. Pass the existing read-only installation token in memory. */
function reader(token, fetchImpl) {
  if (typeof token !== 'string' || !/^[A-Za-z0-9_.-]{1,4096}$/.test(token) || typeof fetchImpl !== 'function')
    throw new TypeError('An in-memory installation credential and fetch implementation are required');
  return async (path) => {
    try {
      const response = await fetchImpl(origin + api + path, {
        method:'GET', redirect:'error', signal:AbortSignal.timeout(15000),
        headers:{authorization:'Bearer '+token,accept:'application/vnd.github+json','x-github-api-version':'2022-11-28',
          'user-agent':'gravitre-agent4-evidence'}
      });
      if (!response?.ok) return {reason:response?.status === 429 ? 'rate_limited' : 'request_unavailable'};
      return {value:await response.json()};
    } catch {
      return {reason:'request_unavailable'};
    }
  };
}
async function collection(get, path, key, clean, maxPages) {
  const items = [];
  const seen = new Set();
  let expected;
  for (let page = 1; page <= maxPages; page++) {
    const {value,reason} = await get(path + (path.includes('?')?'&':'?')+'per_page=100&page='+page);
    if (reason) return failure(reason, items);
    if (!object(value) || !Array.isArray(value[key]) || !count(value.total_count) ||
        value[key].length > 100) return failure('invalid_response', items);
    if (expected === undefined) expected = value.total_count;
    if (expected !== value.total_count) return {state:'incomplete',reason:'changing_results',items};
    try {
      for (const row of value[key]) {
        const item = clean(row);
        if (seen.has(item.id)) return {state:'incomplete',reason:'duplicate_results',items};
        seen.add(item.id);
        items.push(item);
      }
    } catch { return failure('invalid_or_wrong_scope_result', items); }
    if (items.length === expected) return available(items);
    if (items.length > expected || value[key].length === 0)
      return {state:'incomplete',reason:'inconsistent_results',items};
  }
  return {state:'incomplete',reason:'page_cap',items};
}
/** Live binding read kept separate: never treat a stale or unverified ref as latest development. */
export async function readDevelopmentBinding({token,fetchImpl=globalThis.fetch}) {
  const res = await reader(token,fetchImpl)('/branches/development');
  const body=res.value;
  const head=body?.commit?.sha;
  const tree=body?.commit?.commit?.tree?.sha;
  if (res.reason || body?.name !== 'development' || !sha.test(head ?? '') || !sha.test(tree ?? ''))
    return {state:'unavailable',reason:res.reason ?? 'invalid_binding'};
  return {state:'complete',repository:REPOSITORY,development_sha:head,tree_sha:tree};
}
/** Return bounded metadata, not job logs, report bodies, or any write-capable operation. */
export async function collectGitHubEvidence({token,developmentSha,fetchImpl=globalThis.fetch,
    observedAt=new Date().toISOString(),maxPages=2,maxDetailRuns=15}) {
  if (typeof developmentSha !== 'string' || !sha.test(developmentSha) || !timestamp(observedAt))
    throw new TypeError('Exact lowercase development SHA and UTC timestamp required');
  if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 10 ||
      !Number.isInteger(maxDetailRuns) || maxDetailRuns < 0 || maxDetailRuns > 100)
    throw new RangeError('Invalid evidence bounds');
  const get = reader(token,fetchImpl);
  const [runs,checks] = await Promise.all([
    collection(get,'/actions/runs?head_sha='+developmentSha,'workflow_runs',
      row=>runRecord(row,developmentSha),maxPages),
    collection(get,'/commits/'+developmentSha+'/check-runs?filter=all','check_runs',
      row=>checkRecord(row,developmentSha),maxPages)
  ]);
  for (let i=0; i<runs.items.length; i++) {
    const run=runs.items[i];
    if (i>=maxDetailRuns) {
      run.jobs={state:'incomplete',reason:'detail_cap',items:[]};
      run.artifacts={state:'incomplete',reason:'detail_cap',items:[]};
      continue;
    }
    [run.jobs,run.artifacts] = await Promise.all([
      collection(get,'/actions/runs/'+run.id+'/attempts/'+run.run_attempt+'/jobs','jobs',row=>jobRecord(row,run),maxPages),
      collection(get,'/actions/runs/'+run.id+'/artifacts','artifacts',row=>artifactRecord(row,run),maxPages)
    ]);
  }
  return {repository:REPOSITORY,development_sha:developmentSha,observed_at:observedAt,actions:{state:runs.state,
    ...(runs.reason ? {reason:runs.reason} : {}),runs:runs.items},checks};
}
