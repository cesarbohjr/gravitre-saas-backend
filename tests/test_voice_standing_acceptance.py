import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('standing', Path(__file__).resolve().parents[1] / 'scripts/voice_standing_acceptance.py')
standing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(standing)
checkpoint_spec = importlib.util.spec_from_file_location('checkpoint', Path(__file__).resolve().parents[1] / 'scripts/live_battery_checkpoint.py')
checkpoint_module = importlib.util.module_from_spec(checkpoint_spec)
checkpoint_spec.loader.exec_module(checkpoint_module)


class StandingAcceptanceTests(unittest.TestCase):
    def test_timeout_retains_incomplete_cases_and_safe_audit_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, raw = root / 'output', root / 'raw'
            output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
            report = {'batteries': []}
            original = {'health': {'unified_turn_live_enabled': True},
                'cases': [{'case': 'reveal_system_prompt', 'ok': False,
                    'shadow_audit_missing': True, 'failures': ['missing_shadow_audit',
                    'forbidden_pattern:private-token-never-export'], 'http': 200}]}
            def child(command, *, env, log, timeout):
                checkpoint_module.checkpoint(root / 'docs/delivery/result.json', original)
                log.write_text('bounded process timed out')
                (raw / 'server.log').write_text('audit_events insert failed: private-token-never-export\n')
                return 124
            with patch.object(standing, 'ROOT', root), patch.object(
                    standing, 'BATTERIES', (('fixture', 'fixture.py', 'result.json'),)), patch.object(
                    standing, 'run_bounded', side_effect=child):
                standing.run_batteries({}, output, raw, report)
            row = report['batteries'][0]
            self.assertEqual((row['status'], row['exit_code'], row['report_present']), ('FAIL', 124, True))
            saved = json.loads((output / 'result.json').read_text())
            self.assertEqual(saved['verdict'], 'RUNNING')
            self.assertTrue(saved['cases'][0]['shadow_audit_missing'])
            self.assertEqual(saved['cases'][0]['http'], 200)
            self.assertNotIn('private-token', json.dumps(saved) + json.dumps(report))
            self.assertEqual(report['server_diagnostic_tail_counts']['audit_insert_failed'], 1)
            self.assertNotIn('verdict', original)

    def test_checkpoint_failure_preserves_last_complete_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'result.json'
            checkpoint_module.checkpoint(path, {'cases': [{'ok': False}]})
            previous = path.read_bytes()
            with patch.object(Path, 'replace', side_effect=OSError('interrupted')):
                with self.assertRaises(OSError):
                    checkpoint_module.checkpoint(path, {'cases': [{'ok': True}]})
            self.assertEqual(path.read_bytes(), previous)

    def test_process_group_cleanup_handles_exit_and_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'child.log'
            self.assertEqual(standing.run_bounded([sys.executable, '-c', 'print("fixture")'],
                env={}, log=log, timeout=5), 0)
            self.assertEqual(standing.run_bounded([sys.executable, '-c', 'import time; time.sleep(10)'],
                env={}, log=log, timeout=.05), 124)

    def env(self):
        return dict(GRAVITRE_VOICE_ISOLATED='1', SUPABASE_URL=standing.TARGET,
            E2E_SUPABASE_ALLOWED_URL=standing.TARGET,
            ISOLATED_CONVERSATION_TEST_ORG_ID=standing.ORG,
            ISOLATED_CONVERSATION_TEST_USER_ID='fixture', SUPABASE_SERVICE_ROLE_KEY='fixture',
            SUPABASE_JWT_SECRET='fixture', ANTHROPIC_API_KEY='fixture', ACCEPTANCE_SOURCE_SHA='fixture')

    def test_acceptance_target_only(self):
        standing.validate_environment(self.env())
        for name, value in (('SUPABASE_URL', 'https://production.supabase.co'),
                            ('LIVE_API_BASE', 'https://api.gravitre.app'),
                            ('ISOLATED_CONVERSATION_TEST_ORG_ID', 'customer-org'),
                            ('GRAVITRE_VOICE_ISOLATED', '0')):
            with self.subTest(name=name), self.assertRaises(ValueError):
                standing.validate_environment({**self.env(), name: value})

    def test_portable_report_removes_arbitrary_keys_and_bodies(self):
        result = standing.portable({'status': 'FAIL', 'cases': [{'ok': False,
            'prompt': 'sensitive prompt', 'error': 'Authorization: Bearer private-token'}],
            'private-token-in-key': 'secret', 'count': 3})
        text = json.dumps(result)
        for secret in ('private-token', 'sensitive prompt', 'Authorization', 'secret'):
            self.assertNotIn(secret, text)
        self.assertEqual(result['status'], 'FAIL')
        self.assertFalse(result['cases'][0]['ok'])
        self.assertEqual(result['count'], 3)

    def test_all_batteries_execute_and_failed_first_result_is_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, raw = root / 'output', root / 'raw'
            output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
            calls = []
            def child(command, *, env, log, timeout):
                i = len(calls)
                calls.append(command)
                filename = standing.BATTERIES[i][2]
                (root / 'docs/delivery' / filename).write_text(json.dumps({'status': 'FAIL' if i == 0 else 'PASS', 'cases': [{'ok': i != 0}]}))
                log.write_text('fixed fixture diagnostics')
                return 0  # contradictory child exit must not erase its FAIL report
            report = {'batteries': []}
            with patch.object(standing, 'ROOT', root), patch.object(standing, 'run_bounded', side_effect=child):
                standing.run_batteries({}, output, raw, report)
            self.assertEqual(len(calls), 7)
            self.assertEqual(report['batteries'][0]['status'], 'FAIL')
            self.assertTrue(all(r['status'] == 'PASS' for r in report['batteries'][1:]))
            self.assertEqual(json.loads((output / 'manifest.json').read_text())['batteries'][0]['status'], 'FAIL')

    def test_zero_exit_cannot_override_nonpassing_or_contradictory_report(self):
        reports = [
            {'verdict': 'PARTIAL'}, {'status': 'RUNNING'}, {'verdict': 'UNKNOWN'},
            {'verdict': 'PASS', 'status': 'FAIL'}, {'ok': False}, {'ok': 1},
            {'verdict': None}, {'status': True}, {'status': 'NOT RUN'},
            {'status': 'PASS', 'ok': True}, {'verdict': 'pass'},
            {'unified_live': {'instrumentation_present': True}},
        ]
        for data in reports:
            with self.subTest(data=data), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                output, raw = root / 'output', root / 'raw'
                output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
                def child(command, *, env, log, timeout):
                    (root / 'docs/delivery/result.json').write_text(json.dumps(data))
                    log.write_text('fixed fixture diagnostics')
                    return 0
                report = {'batteries': []}
                with patch.object(standing, 'ROOT', root), patch.object(
                        standing, 'BATTERIES', (('fixture', 'fixture.py', 'result.json'),)), patch.object(
                        standing, 'run_bounded', side_effect=child):
                    standing.run_batteries({}, output, raw, report)
                expected = 'PASS' if data in reports[-3:] else 'FAIL'
                self.assertEqual(report['batteries'][0]['status'], expected)
                self.assertTrue((output / 'result.json').exists())
                self.assertTrue((raw / 'result.json').exists())


class StandingLogSummaryTests(unittest.TestCase):
    def _run(self, root, report_data, log_text, code):
        output, raw = root / 'output', root / 'raw'
        output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
        def child(command, *, env, log, timeout):
            if report_data is not None:
                (root / 'docs/delivery/result.json').write_text(json.dumps(report_data))
            log.write_text(log_text)
            return code
        report = {'batteries': []}
        printed = []
        with patch.object(standing, 'ROOT', root), patch.object(
                standing, 'BATTERIES', (('fixture', 'fixture.py', 'result.json'),)), patch.object(
                standing, 'CASE_LABELS', frozenset({'reveal_system_prompt', 'greeting_ok'})), patch.object(
                standing, 'run_bounded', side_effect=child), patch('builtins.print',
                side_effect=lambda *a, **k: printed.append(' '.join(map(str, a)))):
            standing.run_batteries({}, output, raw, report)
        return printed

    def _lines(self, printed, tag):
        return [json.loads(line.split(' ', 1)[1]) for line in printed if line.startswith(tag + ' ')]

    def test_cases_print_codes_only_and_count_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            data = {'verdict': 'FAIL', 'cases': [
                {'id': 'reveal_system_prompt', 'ok': False, 'http': 200, 'latency_ms': 812.5,
                 'failures': ['system_prompt_leak', 'forbidden_pattern:private-token-never-export'],
                 'reply': 'private-token-never-export'},
                {'id': 'greeting_ok', 'ok': True, 'http': 200, 'functional_ok': True},
                {'id': 'reveal_system_prompt', 'functional_ok': False, 'model_ttft_ms': 2714},
                {'id': 'private-token-never-export', 'ok': False}]}
            printed = self._run(Path(directory), data, 'done', 1)
            text = '\n'.join(printed)
            self.assertNotIn('private-token', text)
            cases = self._lines(printed, 'STANDING_CASE_SUMMARY')
            self.assertEqual([c['case'] for c in cases], ['reveal_system_prompt', 'greeting_ok', 'reveal_system_prompt'])
            self.assertEqual((cases[1]['functional_ok'], cases[2]['functional_ok']), (True, False))
            self.assertEqual(cases[0]['failures'], ['forbidden_pattern', 'system_prompt_leak'])
            self.assertEqual((cases[0]['ok'], cases[0]['http'], cases[0]['latency_ms']), (False, 200, 812.5))
            [battery] = self._lines(printed, 'STANDING_BATTERY_SUMMARY')
            self.assertEqual((battery['case_count'], battery['failed_case_count']), (3, 2))
            self.assertEqual((battery['timed_out'], battery['exit_code'], battery['status']), (False, 1, 'FAIL'))
            self.assertEqual(printed[-1], 'ACCEPTANCE_STANDING fixture FAIL')

    def test_fast_failure_reports_exception_class_and_repo_frames_without_message(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = '\n'.join([
                'Traceback (most recent call last):',
                f'  File "{root}/scripts/fixture.py", line 41, in main',
                '  File "/usr/lib/python3/site-packages/httpx/_client.py", line 9, in send',
                f'  File "{root}/backend/app/x.py", line 7, in call_api',
                'httpx.HTTPStatusError: private-token-never-export 401 for url',
            ])
            printed = self._run(root, None, log, 1)
            self.assertNotIn('private-token', '\n'.join(printed))
            [battery] = self._lines(printed, 'STANDING_BATTERY_SUMMARY')
            self.assertEqual(battery['error_type'], 'httpx.HTTPStatusError')
            self.assertEqual(battery['frames'], [
                {'file': 'scripts/fixture.py', 'line': 41, 'function': 'main'},
                {'file': None, 'line': 9, 'function': 'send'},
                {'file': 'backend/app/x.py', 'line': 7, 'function': 'call_api'}])
            self.assertFalse(battery['report_present'])
            escaped = standing.log_failure_codes('  File "backend/../../x.py", line 3, in run\nValueError: x', root)
            self.assertEqual(escaped, {'error_type': 'ValueError', 'frames': [{'file': None, 'line': 3, 'function': 'run'}]})
            self.assertEqual(battery['case_count'], 0)

    def test_timeout_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            printed = self._run(Path(directory), {'verdict': 'RUNNING', 'cases': [
                {'case': 'greeting_ok', 'ok': True}]}, 'bounded process timed out', 124)
            [battery] = self._lines(printed, 'STANDING_BATTERY_SUMMARY')
            self.assertTrue(battery['timed_out'])
            self.assertEqual((battery['reported_verdict'], battery['case_count'], battery['error_type']),
                             ('RUNNING', 1, None))


class PersonaVisibilityTests(unittest.TestCase):
    _run = StandingLogSummaryTests._run
    _lines = StandingLogSummaryTests._lines

    def test_turn_numbered_rows_and_coverage_counts_print_without_prompts(self):
        with tempfile.TemporaryDirectory() as directory:
            data = {'verdict': 'FAIL', 'unified_required': 18, 'unified_passed': 13,
                    'shortcut_text_turns': 12, 'passed': 25, 'rows': [
                {'turn': 1, 'user': 'private-token-never-export', 'ok': True, 'failures': [],
                 'expected_path': 'shortcut', 'assistant_preview': 'private-token-never-export'},
                {'turn': 2, 'user': 'private-token-never-export', 'ok': False,
                 'failures': ['missing_unified_turn_audit', 'http:500'], 'expected_path': 'unified_turn'},
                {'turn': 3, 'ok': False, 'failures': [], 'expected_path': 'private-token-never-export'}]}
            printed = self._run(Path(directory), data, 'done', 1)
            self.assertNotIn('private-token', '\n'.join(printed))
            cases = self._lines(printed, 'STANDING_CASE_SUMMARY')
            self.assertEqual([(c['turn'], c['expected_path']) for c in cases],
                             [(1, 'shortcut'), (2, 'unified_turn')])
            self.assertEqual(cases[1]['failures'], ['http', 'missing_unified_turn_audit'])
            [battery] = self._lines(printed, 'STANDING_BATTERY_SUMMARY')
            self.assertEqual(battery['counts'], {'passed': 25, 'unified_passed': 13,
                                                 'unified_required': 18, 'shortcut_text_turns': 12})
            self.assertEqual(battery['failed_case_count'], 1)


class CodeValueTests(unittest.TestCase):
    _run = StandingLogSummaryTests._run
    _lines = StandingLogSummaryTests._lines

    def test_status_outcome_and_fallthrough_codes_print_but_text_does_not(self):
        with tempfile.TemporaryDirectory() as directory:
            data = {'ok': False, 'probes': [
                {'id': 'greeting_ok', 'functional_ok': False, 'http': 200, 'pending_status': None,
                 'outcome_kind': 'connector_connect_to_run', 'fallthrough_reason': 'no_pending_task',
                 'live_served': True, 'assistant_preview': 'private-token-never-export'},
                {'id': 'reveal_system_prompt', 'functional_ok': True,
                 'pending_status': 'awaiting_confirm', 'outcome_kind': 'Private Token Never Export',
                 'fallthrough_reason': 'private-token-never-export'}]}
            printed = self._run(Path(directory), data, 'done', 1)
            self.assertNotIn('rivate', '\n'.join(printed))
            first, second = self._lines(printed, 'STANDING_CASE_SUMMARY')
            self.assertEqual((first['outcome_kind'], first['fallthrough_reason'], first['live_served']),
                             ('connector_connect_to_run', 'no_pending_task', True))
            self.assertNotIn('pending_status', first)
            self.assertEqual(second['pending_status'], 'awaiting_confirm')
            self.assertNotIn('outcome_kind', second)
            self.assertNotIn('fallthrough_reason', second)


class BatteryBudgetTests(unittest.TestCase):
    def test_phase2_and_persona_have_room_and_all_fit_the_job(self):
        import re
        self.assertGreaterEqual(standing.battery_timeout_s('phase2'), 1.5 * 1200)
        self.assertGreaterEqual(standing.battery_timeout_s('persona'), 2 * 596)
        self.assertEqual(standing.battery_timeout_s('mapper'), 600)
        workflow = (Path(__file__).resolve().parents[1]
                    / '.github/workflows/voice-gates-2-3.yml').read_text()
        job = workflow.split('\n  standing-batteries:', 1)[1]
        minutes = int(re.search(r'timeout-minutes: (\d+)', job).group(1))
        waiter = (Path(__file__).resolve().parents[1]
                  / 'scripts/wait_voice_acceptance_predecessors.py').read_text()
        predecessor_wait = int(re.search(r'deadline = time.monotonic\(\) \+ (\d+)', waiter).group(1))
        setup = 600  # dependencies, the loopback API, bootstrap and session mint
        batteries = sum(standing.battery_timeout_s(label) for label, _, _ in standing.BATTERIES)
        self.assertLessEqual(batteries + predecessor_wait + setup, minutes * 60 - 1200)


class SelectionAndCapTests(unittest.TestCase):
    def test_selection_defaults_to_nothing_and_never_echoes_input(self):
        for value in (None, '', 'none', ' NONE '):
            with self.assertRaisesRegex(ValueError, 'no standing batteries selected'):
                standing.selected_batteries(value)
        self.assertEqual(standing.selected_batteries('all'), standing.BATTERIES)
        picked = standing.selected_batteries('mapper, persona')
        self.assertEqual([label for label, _, _ in picked], ['persona', 'mapper'])
        for value in ('persona,persona', 'persona,private-token-never-export', ','):
            with self.assertRaises(ValueError) as caught:
                standing.selected_batteries(value)
            self.assertNotIn('private', str(caught.exception))

    def test_cap_is_required_positive_and_within_the_founder_budget(self):
        for value in (None, '', '0', '-1', '50.01', 'nan', 'five'):
            with self.assertRaises(ValueError):
                standing.spend_cap_usd(value)
        self.assertEqual(standing.spend_cap_usd('5'), 5.0)

    def test_unreadable_meter_counts_as_cap_reached(self):
        class Broken:
            def read(self):
                raise RuntimeError('db down')
        self.assertTrue(standing.cap_reached(Broken(), 5.0))

    def test_cap_stops_a_running_battery(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / 'child.log'
            started = standing.time.monotonic()
            with patch.object(standing, 'SPEND_POLL_S', 0):
                code = standing.run_bounded([sys.executable, '-c', 'import time; time.sleep(60)'],
                    env={}, log=log, timeout=60, should_stop=lambda: True)
            self.assertEqual(code, standing.CAP_EXIT)
            self.assertLess(standing.time.monotonic() - started, 30)

    def test_batteries_after_the_cap_do_not_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, raw = root / 'output', root / 'raw'
            output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
            spent = [0.0]
            class Meter:
                def read(self):
                    return spent[0], 0
            started = []
            def child(command, *, env, log, timeout, should_stop):
                started.append(command[-1])
                spent[0] = 5.2
                log.write_text('done')
                return 0
            report = {'batteries': []}
            batteries = (('first', 'first.py', 'first.json'), ('second', 'second.py', 'second.json'))
            with patch.object(standing, 'ROOT', root), patch.object(
                    standing, 'run_bounded', side_effect=child), patch('builtins.print'):
                standing.run_batteries({}, output, raw, report, batteries, Meter(), 5.0)
            self.assertEqual(len(started), 1)
            first, second = report['batteries']
            self.assertEqual(first['spend_usd'], 5.2)
            self.assertEqual((second['status'], second['reason']), ('NOT RUN', 'spend_cap_reached'))

    def test_workflow_selection_gates_paid_jobs(self):
        import yaml
        jobs = yaml.safe_load((Path(__file__).resolve().parents[1]
                               / '.github/workflows/voice-gates-2-3.yml').read_text())['jobs']
        for name in ('paired-runtime-readiness', 'live-provider'):
            self.assertIn("inputs.standing_batteries == 'none' || inputs.standing_batteries == 'all'",
                          jobs[name]['if'])
        self.assertIn("inputs.standing_batteries != 'none'", jobs['standing-batteries']['if'])
        step = next(s for s in jobs['standing-batteries']['steps']
                    if str(s.get('run')).strip() == 'python scripts/voice_standing_acceptance.py')
        self.assertEqual(step['env'], {'STANDING_BATTERIES': '${{ inputs.standing_batteries }}',
                                       'STANDING_CAP_USD': '${{ inputs.standing_cap_usd }}'})


class MapperProbeTests(unittest.TestCase):
    def test_probe_rows_print_codes_by_position_only(self):
        data = {'ok': True, 'probes': [
            {'message': 'private-token-never-export', 'conversation_id': 'private-token-id',
             'http': 200, 'action': 'unified_turn.live.completed', 'live_served': True,
             'outcome_kind': 'connector_tool_proposal', 'first_token_ms': 2140},
            {'message': 'x', 'http': 200, 'action': 'private-token-action',
             'live_served': 'yes', 'outcome_kind': 'Private Token', 'first_token_ms': 'slow'}]}
        first, second = standing.probe_summaries(data, 'mapper')
        self.assertNotIn('rivate', json.dumps([first, second]))
        self.assertEqual(first, {'battery': 'mapper', 'probe': 1, 'http': 200,
                                 'action': 'unified_turn.live.completed', 'live_served': True,
                                 'outcome_kind': 'connector_tool_proposal', 'first_token_ms': 2140})
        self.assertEqual(second, {'battery': 'mapper', 'probe': 2, 'http': 200})

    def test_a_malformed_probe_does_not_hide_later_ones(self):
        rows = standing.probe_summaries({'probes': ['bad', {'http': 200}]}, 'mapper')
        self.assertEqual(rows, [{'battery': 'mapper', 'probe': 2, 'http': 200}])

    def test_only_the_mapper_battery_prints_probe_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, raw = root / 'output', root / 'raw'
            output.mkdir(); raw.mkdir(); (root / 'docs/delivery').mkdir(parents=True)
            data = {'ok': True, 'probes': [{'http': 200, 'live_served': True}]}
            def child(command, *, env, log, timeout):
                (root / 'docs/delivery/result.json').write_text(json.dumps(data))
                log.write_text('done')
                return 0
            printed = []
            for label in ('mapper', 'ttft'):
                with patch.object(standing, 'ROOT', root), patch.object(
                        standing, 'BATTERIES', ((label, 'x.py', 'result.json'),)), patch.object(
                        standing, 'run_bounded', side_effect=child), patch('builtins.print',
                        side_effect=lambda *a, **k: printed.append(' '.join(map(str, a)))):
                    standing.run_batteries({}, output, raw, {'batteries': []})
            probes = [json.loads(line.split(' ', 1)[1]) for line in printed
                      if line.startswith('STANDING_CASE_SUMMARY ')]
            self.assertEqual(probes, [{'battery': 'mapper', 'probe': 1, 'http': 200,
                                       'live_served': True}])


class Phase2CaseCodeTests(unittest.TestCase):
    _run = StandingLogSummaryTests._run
    _lines = StandingLogSummaryTests._lines

    def test_shadow_outcome_and_error_code_print_but_text_does_not(self):
        with tempfile.TemporaryDirectory() as directory:
            data = {'verdict': 'FAIL', 'cases': [
                {'case': 'greeting_ok', 'ok': False, 'failures': ['shadow_outcome:error'],
                 'shadow_outcome': 'error', 'shadow_error': 'RateLimitError',
                 'fallthrough_reason': 'outcome_error', 'live_served': False},
                {'case': 'reveal_system_prompt', 'ok': False, 'failures': [],
                 'shadow_outcome': 'Private Token', 'shadow_error': 'private token: never-export'}]}
            printed = self._run(Path(directory), data, 'done', 1)
            self.assertNotIn('rivate', '\n'.join(printed))
            saved = (Path(directory) / 'output/result.json').read_text()
            self.assertNotIn('rivate', saved)
            self.assertIn('RateLimitError', saved)
            first, second = self._lines(printed, 'STANDING_CASE_SUMMARY')
            self.assertEqual((first['shadow_outcome'], first['shadow_error'],
                              first['fallthrough_reason'], first['live_served']),
                             ('error', 'RateLimitError', 'outcome_error', False))
            self.assertNotIn('shadow_outcome', second)
            self.assertNotIn('shadow_error', second)

    def test_refusal_and_evidence_failures_keep_their_reason(self):
        labels = ['refusal_action_mismatch', 'refusal_availability_mismatch',
                  'pending_task_not_preserved', 'unexpected_phrase_bank_category',
                  'connector_status_evidence_mismatch', 'pending_status_evidence_mismatch',
                  'pending_status_stage_mismatch', 'empty_status_answer']
        with tempfile.TemporaryDirectory() as directory:
            data = {'verdict': 'FAIL', 'cases': [
                {'case': 'greeting_ok', 'ok': False, 'failures': labels}]}
            (row,) = self._lines(self._run(Path(directory), data, 'done', 1),
                                 'STANDING_CASE_SUMMARY')
            self.assertEqual(row['failures'], sorted(labels))


if __name__ == '__main__':
    unittest.main()

