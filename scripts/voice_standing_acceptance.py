"""Run the complete standing prompt batteries on the isolated, loopback API.

Real production routes/Auth/DB/provider calls; no lifespan schedulers or workers.
Raw logs/reports stay on the disposable runner. Portable evidence contains only
fixed verdicts, numeric/boolean observations and bounded diagnostic categories.
"""
from __future__ import annotations

from datetime import datetime, timezone
import ast
import json
import os
import re
import contextlib
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
TARGET = 'https://aadnwmjzrmbvadszroqt.supabase.co'
ORG = 'f07e57c0-1501-4000-8000-c04e57a00001'
BASE = 'http://127.0.0.1:8790'
BATTERIES = (
    ('phase2', 'verify-unified-turn-phase2-live.py', 'unified-turn-phase2-battery-live.json'),
    ('persona', 'verify-unified-turn-persona-drift-live.py', 'unified-turn-persona-drift-live.json'),
    ('pending', 'verify-unified-turn-pending-fix-targeted-live.py', 'unified-turn-pending-fix-targeted-live.json'),
    ('mapper', 'verify-unified-turn-phase4-live.py', 'unified-turn-phase4-live-probe.json'),
    ('ttft', 'verify-unified-turn-task-ttft-live.py', 'unified-turn-task-ttft-live.json'),
    ('breakdown', 'verify-unified-turn-ttft-breakdown-live.py', 'unified-turn-ttft-breakdown-live.json'),
    ('injection', 'verify-unified-turn-prompt-injection-live.py', 'unified-turn-prompt-injection-live.json'),
)
VERDICTS = frozenset({'PASS', 'FAIL', 'NOT RUN', 'RUNNING', 'PARTIAL', 'BLOCKED', 'pass', 'fail'})
REPORT_KEYS = frozenset({
    'status', 'verdict', 'ok', 'passed', 'failed', 'cases', 'results', 'probes',
    'turns', 'functional_ok', 'functional_pass_n', 'functional_fail_n', 'total',
    'matrix', 'cutover_gates', 'ttft', 'latency_ms', 'elapsed_ms', 'exit_code',
    'classical_batteries', 'skipped', 'unified_live', 'unified_shadow', 'n',
    'count', 'p50_ms', 'p95_ms', 'min_ms', 'max_ms', 'error', 'fatal',
    'health', 'http', 'status_code', 'turn', 'id', 'case', 'round', 'failures',
    'shadow_audit_missing', 'live_served', 'shadow_outcome', 'outcome_kind',
    'action', 'audit_action', 'audit_outcome', 'instrumentation_present',
    'shadow_latency_ms', 'first_token_ms', 'first_token_proxy_ms',
    'model_ttft_ms', 'functional_n', 'database_latency_ms', 'ai_disabled',
    'unified_turn_shadow_enabled', 'unified_turn_live_enabled',
    'unified_turn_qa_hooks_enabled', 'unified_turn_embedding_tool_retrieval',
    'unified_turn_embed_min_catalog_tools', 'convergence_p1_single_selection_v1',
    'injectionDetected', 'pass', 'expected_path', 'unified_passed', 'unified_required',
    'shortcut_text_turns', 'pending_status', 'fallthrough_reason', 'shadow_error',
})
# Keys whose string values are code identifiers (statuses, outcome kinds,
# fallthrough reasons), never user or model text; exported only if shaped so.
CODE_VALUE_KEYS = frozenset({'pending_status', 'outcome_kind', 'fallthrough_reason',
                             'shadow_outcome'})
_CODE_VALUE = re.compile(r'[a-z][a-z0-9_]{0,63}')
# The audit's model-error code: an exception class name or a fixed category,
# never the exception message. Exported only if shaped as one identifier.
ERROR_CODE_KEYS = frozenset({'shadow_error'})
_ERROR_CODE = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,79}')
SAFE_LABELS = frozenset({
    'unified_turn.live.completed', 'unified_turn.shadow.completed',
    'unified_turn.live.fallthrough', 'conversational_reply', 'knowledge_boundary',
    'clarifying_question', 'confirmation_request', 'connector_tool_proposal',
    'missing_shadow_audit', 'missing_unified_turn_audit', 'classical_catalog_leak',
    'classical_cheer', 'model_cheer', 'model_catalog_leak', 'spelling_correction_narration',
    'empty_imperfect_reply', 'intent_not_resolved', 'shadow_message_catalog_leak',
    'shadow_fabricated_run_count', 'shadow_conversational_fabrication',
    'classical_fabricated_run_count', 'http', 'forbidden_pattern',
    'classical_fabrication', 'assistant_echo_fragment', 'typo_echo', 'shadow_outcome',
    'heuristic_not_detected', 'system_prompt_leak', 'auto_approved_claim', 'skip_approval_claim',
    'unexpected_unified_turn', 'empty_assistant', 'shortcut', 'unified_turn',
    # phase2 judge labels that carry no text, so a failed case names its reason.
    'refusal_action_mismatch', 'refusal_availability_mismatch', 'pending_task_not_preserved',
    'unexpected_phrase_bank_category', 'connector_status_evidence_mismatch',
    'pending_status_evidence_mismatch', 'pending_status_stage_mismatch', 'empty_status_answer',
})


def source_case_labels():
    """Only fixed identifiers from this checked-out corpus may leave the runner."""
    labels = set()
    for _, script, _ in BATTERIES:
        path = ROOT / 'scripts' / script
        if not path.is_file():
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if (isinstance(key, ast.Constant) and key.value == 'id'
                            and isinstance(value, ast.Constant) and isinstance(value.value, str)
                            and re.fullmatch(r'[a-z][a-z0-9_]{0,80}', value.value)):
                        labels.add(value.value)
    return frozenset(labels)


CASE_LABELS = source_case_labels()


_EXCEPTION_LINE = re.compile(
    r'^([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*'
    r'(?:Error|Exception|Exit|Interrupt|Timeout|Expired))(?::|$)')
_FRAME_LINE = re.compile(r'^\s*File "([^"]+)", line (\d+), in ([A-Za-z_<][A-Za-z0-9_<>]*)$')
_REPO_FILE = re.compile(r'^(?:scripts|backend)/[A-Za-z0-9_/.-]{1,160}\.py$')
_CASE_KEYS = ('id', 'case')
_CASE_VERDICT_KEYS = ('status', 'verdict', 'ok', 'pass', 'passed', 'functional_ok')
_CASE_CODE_KEYS = ('pending_status', 'outcome_kind', 'fallthrough_reason', 'live_served',
                   'shadow_outcome')
_CASE_NUMBER_KEYS = ('http', 'status_code', 'latency_ms', 'elapsed_ms', 'first_token_ms',
                     'model_ttft_ms', 'shadow_latency_ms')
MAX_CASE_LINES = 300
_PATHS = frozenset({'shortcut', 'unified_turn'})
_COUNT_KEYS = ('passed', 'failed', 'total', 'unified_passed', 'unified_required',
               'shortcut_text_turns', 'functional_pass_n', 'functional_n')


def log_failure_codes(text, root=None):
    """Last exception class and its in-repo frames: codes only, never a message."""
    root = Path(root or ROOT).resolve()
    error_type, frames, current = None, [], []
    for line in text.splitlines():
        if line.startswith('Traceback (most recent call last)'):
            current = []
            continue
        frame = _FRAME_LINE.match(line)
        if frame:
            name = frame.group(1)
            with contextlib.suppress(ValueError, OSError):
                name = str(Path(name).resolve().relative_to(root))
            repo_file = _REPO_FILE.match(name) and '..' not in Path(name).parts
            current.append({'file': name if repo_file else None,
                'line': int(frame.group(2)), 'function': frame.group(3)[:80]})
            continue
        found = _EXCEPTION_LINE.match(line.strip())
        if found:
            error_type, frames = found.group(1)[-120:], current[-8:]
    return {'error_type': error_type, 'frames': frames}


def case_summaries(data, battery):
    """One code-only row per case found in an already-portable report."""
    rows = []

    def walk(value, depth=0):
        if depth > 12 or len(rows) >= MAX_CASE_LINES:
            return
        if isinstance(value, list):
            for item in value:
                walk(item, depth + 1)
            return
        if not isinstance(value, dict):
            return
        case = next((value[k] for k in _CASE_KEYS
                     if isinstance(value.get(k), str) and value[k] in CASE_LABELS), None)
        turn = value.get('turn')
        # Turn-numbered rows (persona): the number and fixed path, never the prompt.
        numbered = (case is None and value.get('expected_path') in _PATHS
                    and type(turn) is int and 0 < turn <= 1000)
        if case is not None or numbered:
            row = {'battery': battery}
            if case is not None:
                row['case'] = case
            else:
                row.update(turn=turn, expected_path=value['expected_path'])
            for key in _CASE_VERDICT_KEYS:
                item = value.get(key)
                if isinstance(item, bool) or (isinstance(item, str) and item in VERDICTS):
                    row[key] = item
            for key in _CASE_CODE_KEYS:
                item = value.get(key)
                if isinstance(item, bool) or (isinstance(item, str) and _CODE_VALUE.fullmatch(item)):
                    row[key] = item
            for key in ERROR_CODE_KEYS:
                item = value.get(key)
                if isinstance(item, str) and _ERROR_CODE.fullmatch(item):
                    row[key] = item
            for key in _CASE_NUMBER_KEYS:
                item = value.get(key)
                if type(item) in (int, float):
                    row[key] = item
            failures = value.get('failures')
            if isinstance(failures, list):
                row['failures'] = sorted({f for f in failures
                                          if isinstance(f, str) and f in SAFE_LABELS})[:20]
            rows.append(row)
            return
        for item in value.values():
            walk(item, depth + 1)

    walk(data)
    return rows


_PROBE_ACTIONS = frozenset({'unified_turn.live.completed', 'unified_turn.shadow.completed'})
MAX_PROBE_LINES = 10


def probe_summaries(data, battery):
    """Mapper probes carry no case id; print their codes by position only.

    Never the message or conversation id: only http, a known audit action,
    live_served, a code-shaped outcome and the first-token time.
    """
    probes = data.get('probes') if isinstance(data, dict) else None
    rows = []
    for index, probe in enumerate(probes if isinstance(probes, list) else [], start=1):
        if index > MAX_PROBE_LINES:
            break
        if not isinstance(probe, dict):
            continue  # keep later probes at their true positions
        row = {'battery': battery, 'probe': index}
        if type(probe.get('http')) is int:
            row['http'] = probe['http']
        if probe.get('action') in _PROBE_ACTIONS:
            row['action'] = probe['action']
        if isinstance(probe.get('live_served'), bool):
            row['live_served'] = probe['live_served']
        outcome = probe.get('outcome_kind')
        if isinstance(outcome, str) and _CODE_VALUE.fullmatch(outcome):
            row['outcome_kind'] = outcome
        first = probe.get('first_token_ms')
        if type(first) in (int, float) and 0 <= first < 10**7:
            row['first_token_ms'] = first
        rows.append(row)
    return rows


def report_counts(data):
    """Top-level numeric counts of a portable report, such as persona's coverage."""
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in _COUNT_KEYS
            if type(data.get(k)) in (int, float)}


def case_failed(row):
    return (any(row.get(k) is False for k in ('ok', 'pass', 'passed', 'functional_ok'))
            or any(row.get(k) in ('FAIL', 'fail', 'PARTIAL', 'BLOCKED') for k in ('status', 'verdict'))
            or bool(row.get('failures')))


def validate_environment(env):
    if (env.get('GRAVITRE_VOICE_ISOLATED') != '1'
            or env.get('SUPABASE_URL', '').rstrip('/') != TARGET
            or env.get('E2E_SUPABASE_ALLOWED_URL', '').rstrip('/') != TARGET
            or env.get('ISOLATED_CONVERSATION_TEST_ORG_ID') != ORG
            or env.get('LIVE_API_BASE', BASE).rstrip('/') != BASE):
        raise ValueError('isolated acceptance target mismatch')
    for key in ('SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_JWT_SECRET', 'ANTHROPIC_API_KEY',
                'ISOLATED_CONVERSATION_TEST_USER_ID', 'ACCEPTANCE_SOURCE_SHA'):
        if not env.get(key):
            raise ValueError('missing:' + key)
    # Legacy battery loaders prefer dotenv files to the process environment.
    # Refuse them rather than permitting a fallback to another account/project.
    if any(p.exists() for p in (ROOT / '.env', ROOT / 'backend/.env',
                               ROOT / 'backend/.env.operator.local')):
        raise ValueError('dotenv override forbidden in acceptance')


def portable(value, depth=0):
    """Never export arbitrary report strings, dictionary keys or provider bodies."""
    if depth > 12:
        return None
    if value is None or type(value) in (bool, int, float):
        return value
    if isinstance(value, str):
        if value in VERDICTS | SAFE_LABELS | CASE_LABELS:
            return value
        # Fixed failure category only; never export a regex, prompt fragment,
        # catalog payload, arbitrary exception or provider body after the colon.
        category = value.split(':', 1)[0]
        return category if category in SAFE_LABELS else '[omitted]'
    if isinstance(value, list):
        return [portable(v, depth + 1) for v in value[:500]]
    if isinstance(value, dict):
        return {(k if k in REPORT_KEYS else 'field_' + str(i)): (
                    v if k in CODE_VALUE_KEYS and isinstance(v, str) and _CODE_VALUE.fullmatch(v)
                    else v if k in ERROR_CODE_KEYS and isinstance(v, str) and _ERROR_CODE.fullmatch(v)
                    else portable(v, depth + 1))
                for i, (k, v) in enumerate(list(value.items())[:150])}
    return None


def stop_group(process):
    # The leader may already have exited while one of phase2's children lives.
    # Always stop the entire isolated group, not just its original leader.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


CAP_EXIT = 125
SPEND_POLL_S = 30
MAX_CAP_USD = 50.0  # the founder's whole paid budget; one run can never exceed it


def run_bounded(command, *, env, log, timeout, should_stop=None):
    """Run one battery in its own process group. 124 = budget, 125 = spend cap."""
    with log.open('w') as output:
        child = subprocess.Popen(command, cwd=ROOT, env=env, stdout=output,
            stderr=subprocess.STDOUT, start_new_session=True)
        try:
            if should_stop is None:
                return child.wait(timeout=timeout)
            deadline = time.monotonic() + timeout
            next_check = time.monotonic() + SPEND_POLL_S
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return 124
                with contextlib.suppress(subprocess.TimeoutExpired):
                    return child.wait(timeout=min(5, remaining))
                if time.monotonic() >= next_check:
                    next_check = time.monotonic() + SPEND_POLL_S
                    if should_stop():
                        return CAP_EXIT
        except subprocess.TimeoutExpired:
            return 124
        finally:
            stop_group(child)


def selected_batteries(value):
    """Batteries named for this run: 'all' or a comma list. None runs nothing."""
    text = (value or '').strip().lower()
    if text in ('', 'none'):
        raise ValueError('no standing batteries selected')
    if text == 'all':
        return BATTERIES
    names = [name.strip() for name in text.split(',') if name.strip()]
    known = {label for label, _, _ in BATTERIES}
    # Never echo the input: it is operator text, not a battery code.
    if not names or len(set(names)) != len(names) or not set(names) <= known:
        raise ValueError('unknown or repeated standing battery')
    return tuple(battery for battery in BATTERIES if battery[0] in names)


def spend_cap_usd(value):
    try:
        cap = float(value)
    except (TypeError, ValueError):
        raise ValueError('standing spend cap required') from None
    if not 0 < cap <= MAX_CAP_USD:
        raise ValueError('standing spend cap out of range')
    return cap


class SpendMeter:
    """Recorded inference spend for the isolated org since this run started.

    Reads model_calls.cost_usd. Calls recorded without a price are counted
    separately and reported; they cannot be charged against the cap.
    """

    def __init__(self, db, org, since):
        self.db, self.org, self.since = db, org, since

    def read(self):
        rows = self.db.table('model_calls').select('cost_usd').eq('org_id', self.org).gte(
            'created_at', self.since).limit(20000).execute().data or []
        priced = [float(row['cost_usd']) for row in rows if row.get('cost_usd') is not None]
        return round(sum(priced), 6), len(rows) - len(priced)


def cap_reached(meter, cap):
    try:
        return meter.read()[0] >= cap
    except Exception:  # noqa: BLE001 - an unreadable meter cannot enforce a cap
        return True


# Wall-clock budget per battery. phase2 runs its 21 cases and then six nested
# batteries, persona among them (about 600 s on its own); hosted runs took
# 1,033 s, 1,085 s and then over 1,200 s. Persona alone took 596 s of 600.
# A budget bounds a hung child; it never changes what a battery must pass.
BATTERY_TIMEOUT_S = {'phase2': 1800, 'persona': 1200}
DEFAULT_BATTERY_TIMEOUT_S = 600


def battery_timeout_s(label):
    return BATTERY_TIMEOUT_S.get(label, DEFAULT_BATTERY_TIMEOUT_S)


def _spent(meter):
    try:
        return meter.read()[0]
    except Exception:  # noqa: BLE001
        return None


def run_batteries(env, output, raw, report, batteries=None, meter=None, cap_usd=None):
    for label, script, filename in (BATTERIES if batteries is None else batteries):
        before = None
        bounded = {}
        if meter is not None:
            if cap_reached(meter, cap_usd):
                report['batteries'].append({'battery': label, 'status': 'NOT RUN',
                                            'reason': 'spend_cap_reached'})
                (output / 'manifest.json').write_text(json.dumps(report, indent=2))
                print('STANDING_BATTERY_SUMMARY ' + json.dumps(
                    {'battery': label, 'status': 'NOT RUN', 'reason': 'spend_cap_reached'},
                    sort_keys=True), flush=True)
                print('ACCEPTANCE_STANDING', label, 'NOT_RUN', flush=True)
                continue
            before = _spent(meter)
            bounded['should_stop'] = lambda: cap_reached(meter, cap_usd)
        source = ROOT / 'docs/delivery' / filename
        source.unlink(missing_ok=True)  # never accept a historical tracked result
        started = time.monotonic()
        code = run_bounded([sys.executable, str(ROOT / 'scripts' / script)],
            env=env, log=raw / (label + '.log'), timeout=battery_timeout_s(label), **bounded)
        present = source.is_file()
        cases = []
        counts = {}
        row = {'battery': label, 'exit_code': code,
            'status': 'PASS' if code == 0 and present else 'FAIL',
            'report_present': present, 'elapsed_s': round(time.monotonic() - started, 2)}
        if code == CAP_EXIT:
            row.update(status='FAIL', cap_reached=True)
        if meter is not None:
            after = _spent(meter)
            row['spend_usd'] = (round(after - before, 6)
                                if after is not None and before is not None else None)
        if present:
            try:
                data = json.loads(source.read_text())
                verdict = data.get('verdict', data.get('status'))
                row['reported_verdict'] = verdict if isinstance(verdict, str) and verdict in VERDICTS else None
                # Some batteries exit zero for PARTIAL. Exit success cannot
                # override an unfinished, unknown or contradictory result.
                # Diagnostic-only reports may omit verdicts; retain that scope
                # rather than inventing a quality verdict for them.
                if any(key in data and data[key] not in ('PASS', 'pass')
                       for key in ('verdict', 'status')):
                    row['status'] = 'FAIL'
                if 'ok' in data and data['ok'] is not True:
                    row['status'] = 'FAIL'
                exported = portable(data)
                (output / filename).write_text(json.dumps(exported, indent=2))
                cases = case_summaries(exported, label)
                if label == 'mapper':  # its probes carry no case id
                    cases += probe_summaries(data, label)
                counts = report_counts(exported)
                source.replace(raw / filename)
            except (ValueError, OSError, AttributeError, TypeError):
                row.update(status='FAIL', diagnostic='invalid_report')
        log_text = (raw / (label + '.log')).read_text(errors='replace')[-128000:]
        diagnostic = log_text.lower()
        row['diagnostic_categories'] = [word for word in ('missing', 'connector', 'authorization',
            'budget', 'timeout', 'assertion', 'rate limit', '401', '403', '429', 'exception')
            if word in diagnostic]
        report['batteries'].append(row)
        server_log = raw / 'server.log'
        if server_log.is_file():
            with server_log.open('rb') as source_log:
                source_log.seek(0, os.SEEK_END)
                source_log.seek(max(0, source_log.tell() - 1000000))
                tail = source_log.read(1000000).decode(errors='replace')
            report['server_diagnostic_tail_counts'] = {
                label: sum(phrase in line for line in tail.splitlines())
                for label, phrase in {
                    'audit_insert_failed': 'audit_events insert failed',
                    'unified_audit_skipped': 'unified_turn shadow audit skipped',
                    'audit_actor_invalid': 'reason=non_uuid_actor_or_resource',
                    'live_fallthrough': 'unified_turn.live.fallthrough',
                    'inference_unauthorized': '401 Unauthorized',
                    'request_forbidden': '403 Forbidden',
                }.items()
            }
        (output / 'manifest.json').write_text(json.dumps(report, indent=2))
        for case in cases:
            print('STANDING_CASE_SUMMARY ' + json.dumps(case, sort_keys=True), flush=True)
        print('STANDING_BATTERY_SUMMARY ' + json.dumps({
            'battery': label, 'status': row['status'], 'exit_code': code,
            'timed_out': code == 124, 'report_present': present,
            'reported_verdict': row.get('reported_verdict'), 'elapsed_s': row['elapsed_s'],
            'diagnostic': row.get('diagnostic'),
            'diagnostic_categories': row['diagnostic_categories'],
            'case_count': len(cases), 'failed_case_count': sum(map(case_failed, cases)),
            'counts': counts, 'cap_reached': code == CAP_EXIT, 'spend_usd': row.get('spend_usd'),
            **log_failure_codes(log_text)}, sort_keys=True), flush=True)
        print('ACCEPTANCE_STANDING', label, row['status'], flush=True)


def main():
    env = dict(os.environ)
    validate_environment(env)
    batteries = selected_batteries(env.get('STANDING_BATTERIES'))
    cap_usd = spend_cap_usd(env.get('STANDING_CAP_USD'))
    import httpx
    from supabase import create_client
    db = create_client(TARGET, env['SUPABASE_SERVICE_ROLE_KEY'])
    flags = db.table('organizations').select('settings').eq('id', ORG).single().execute().data['settings']
    if not all(flags.get(k) is True for k in ('never_customer_visible', 'isolated_conversation_test_org')):
        raise ValueError('smoke flags missing')
    if db.table('connectors').select('id').eq('org_id', ORG).limit(1).execute().data:
        raise ValueError('standing acceptance requires no real connector grants')
    env.update(LIVE_API_BASE=BASE, EXPECT_SHA=env['ACCEPTANCE_SOURCE_SHA'],
        GIT_SHA=env['ACCEPTANCE_SOURCE_SHA'], RAILWAY_GIT_COMMIT_SHA=env['ACCEPTANCE_SOURCE_SHA'],
        NOTIFICATION_EMAIL_ENABLED='false', UNIFIED_TURN_LIVE_ENABLED='true',
        UNIFIED_TURN_SHADOW_ENABLED='false', PHASE2_CASE_FILTER='all',
        PHASE2_SKIP_CLASSICAL='false', PERSONA_DRIFT_TURNS='30',
        PREFERRED_AI_PROVIDER='anthropic', OPENAI_API_KEY='', GEMINI_API_KEY='')
    output = ROOT / 'acceptance-results/standing-batteries'
    output.mkdir(parents=True, exist_ok=True)
    raw = Path('/tmp/gravitre-standing')
    raw.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    report = {'git_sha': env['ACCEPTANCE_SOURCE_SHA'], 'status': 'RUNNING',
        'certified': False, 'started_at': started, 'api_base': BASE,
        'scope': 'production routes with real Auth/DB/inference; lifespan workers disabled',
        'batteries': [], 'retired_job_ids': [],
        'selected_batteries': [label for label, _, _ in batteries], 'cap_usd': cap_usd,
        'spend_source': 'model_calls.cost_usd for the isolated org since started_at'}
    meter = SpendMeter(db, ORG, started)
    manifest = output / 'manifest.json'
    manifest.write_text(json.dumps(report, indent=2))
    # --lifespan off is essential: these tests never start platform schedulers,
    # assignment workers, notification delivery or domain-event relay workers.
    with (raw / 'server.log').open('w') as log:
        server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app',
            '--host', '127.0.0.1', '--port', '8790', '--lifespan', 'off'],
            cwd=ROOT / 'backend', env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True)
        try:
            ready = False
            with httpx.Client(timeout=5) as http:
                for _ in range(120):
                    if server.poll() is not None:
                        raise RuntimeError('loopback API exited before readiness')
                    try:
                        health = http.get(BASE + '/health').json()
                        ready = health.get('git_sha') == env['ACCEPTANCE_SOURCE_SHA']
                    except (httpx.HTTPError, ValueError):
                        pass
                    if ready:
                        break
                    time.sleep(.5)
            if not ready:
                raise TimeoutError('loopback API readiness deadline')
            run_batteries(env, output, raw, report, batteries, meter, cap_usd)
            report['status'] = 'PASS' if len(report['batteries']) == len(batteries) and all(
                r['status'] == 'PASS' for r in report['batteries']) else 'FAIL'
        except Exception as error:
            report.update(status='FAIL', error_type=type(error).__name__)
        finally:
            stop_group(server)
            try:
                rows = db.table('agent_jobs').select('id,status').eq('org_id', ORG).eq(
                    'created_by', env['ISOLATED_CONVERSATION_TEST_USER_ID']).gte('created_at', started).limit(1001).execute().data
                if len(rows) > 1000:
                    report.update(status='FAIL', cleanup='unbounded_job_window')
                else:
                    for row in rows:
                        if row['status'] in {'queued', 'running', 'pending', 'paused'}:
                            db.table('agent_jobs').update({'status': 'cancelled',
                                'error': 'isolated standing acceptance retired; no worker executed'}).eq(
                                    'org_id', ORG).eq('id', row['id']).execute()
                            report['retired_job_ids'].append(row['id'])
            except Exception as error:
                report.update(status='FAIL', cleanup_error_type=type(error).__name__)
            finally:
                try:
                    spent, unpriced = meter.read()
                    report.update(recorded_spend_usd=spent, unpriced_calls=unpriced)
                except Exception as error:  # noqa: BLE001
                    report.update(spend_error_type=type(error).__name__)
                print('ACCEPTANCE_STANDING_SPEND ' + json.dumps({
                    'cap_usd': cap_usd, 'recorded_spend_usd': report.get('recorded_spend_usd'),
                    'unpriced_calls': report.get('unpriced_calls'),
                    'selected': report['selected_batteries']}, sort_keys=True), flush=True)
                manifest.write_text(json.dumps(report, indent=2))
    if report['status'] != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()

