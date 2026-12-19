import importlib.util
from pathlib import Path
import unittest
import asyncio
import time
import hashlib
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('paired', Path(__file__).resolve().parents[1] / 'scripts/voice_paired_live.py')
paired = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paired)


class IsolationTests(unittest.TestCase):
    def test_cancel_deadline_never_moves_to_recording_end(self):
        for elapsed, failed in ((.5, False), (.509, True), (None, True)):
            with self.subTest(elapsed=elapsed):
                capture = paired.Capture()
                capture.started, capture.interrupt_at, capture.interrupted_reply = 0, 10, 7
                capture.original_token_cancelled_at = 10.1
                if elapsed is not None:
                    capture.speech_by_reply[7] = 10 + elapsed
                result = paired.interruption_cutoff_observations(capture, bytes(64000))
                self.assertEqual(result.get('status') == 'FAIL', failed)
                self.assertEqual(result['cutoff_reference'], 'interruption_input_start')
                self.assertEqual(result['cutoff_limit_ms'], 500)
                if elapsed is not None:
                    self.assertLess(result['received_cutoff_from_cancel_input_end_ms'], 0)

    def test_audio_gap_cannot_hide_late_or_missing_work_cancellation(self):
        for observed, failed in ((10.4, False), (10.5, False), (10.51, True), (None, True)):
            with self.subTest(observed=observed):
                capture = paired.Capture()
                capture.started, capture.interrupt_at, capture.interrupted_reply = 0, 10, 7
                capture.speech_by_reply[7] = 10.1
                capture.original_token_cancelled_at = observed
                result = paired.interruption_cutoff_observations(capture, bytes(64000))
                self.assertEqual(result.get('status') == 'FAIL', failed)
                self.assertEqual(result['logical_cancel_timing'], 'event_loop_observation_upper_bound')

    def test_work_cancel_is_graded_from_the_providers_confirmation_with_a_backstop(self):
        # Founder decision 2026-12-19: within 50 ms of the provider confirming
        # the interrupting turn, and never later than 1000 ms after the client's start.
        import struct
        loud = struct.pack('<32000h', *([8000] * 32000))
        proposal = lambda ms: {'stage': paired.SPEECH_CONFIRMED_STAGE, 'from_input_start_ms': ms}
        classified = lambda ms, kind='stop_command', latency=1: {
            'stage': paired.CLASSIFICATION_STAGE, 'from_input_start_ms': ms, 'classification': kind,
            'decision_latency_ms': latency}
        # The interrupting turn: confirmed, then classified as an interruption 1 ms later.
        confirm = lambda ms: [proposal(ms), classified(ms + 1)]
        onset = lambda ms: {'stage': paired.INPUT_ONSET_STAGE, 'from_input_start_ms': ms}

        def run(cancelled_at, timeline, pcm=loud):
            capture = paired.Capture()
            capture.started, capture.interrupt_at, capture.interrupted_reply = 0, 10, 7
            capture.speech_by_reply[7] = 10.1
            capture.original_token_cancelled_at = cancelled_at
            capture.interruption_timeline = timeline
            return paired.interruption_cutoff_observations(capture, pcm)

        # The live trial that failed the old rule: confirmed at 582 ms, cancelled 6 ms later.
        result = run(10.588, [onset(10068), *confirm(10582)])
        self.assertNotEqual(result.get('status'), 'FAIL')
        self.assertEqual(result['work_cancel_reference'], 'speech_confirmed')
        self.assertEqual(result['speech_confirmed_ms'], 582)
        self.assertAlmostEqual(result['work_cancel_from_reference_ms'], 6, places=3)
        self.assertEqual((result['work_cancel_limit_ms'], result['work_cancel_backstop_ms']), (50, 1000))
        self.assertAlmostEqual(result['original_token_cancel_observed_ms'], 588, places=3)
        self.assertEqual(result['interruption_ingress_ms'], 68)  # reported, not graded
        # Exactly at the limit passes; a slow runtime after confirmation fails.
        self.assertNotEqual(run(10.632, confirm(10582)).get('status'), 'FAIL')
        result = run(10.633, confirm(10582))
        self.assertEqual(result.get('logical_cancel_error'), 'OriginalWorkCancellationDeadlineExceeded')
        # A badly slow confirmation fails the backstop even with a prompt cancel.
        self.assertNotEqual(run(11.0, confirm(10995)).get('status'), 'FAIL')
        self.assertEqual(run(11.001, confirm(10995)).get('status'), 'FAIL')
        # Work cancelled before the provider confirmed speech fails.
        result = run(10.3, confirm(10582))
        self.assertEqual(result.get('logical_cancel_error'), 'WorkCancelledBeforeSpeechConfirmed')
        self.assertNotEqual(run(10.57, confirm(10582)).get('status'), 'FAIL')
        # A missing cancellation fails.
        self.assertEqual(run(None, confirm(10582)).get('status'), 'FAIL')
        # No confirmation observed, or one from before the interruption: the
        # earlier 500 ms rule from the client's start applies.
        for timeline in ([], confirm(9000), [onset(10068)], [proposal(10582)], [proposal(10582), classified(10583, 'backchannel')]):
            result = run(10.588, timeline)
            self.assertEqual(result.get('status'), 'FAIL')
            self.assertEqual(result['work_cancel_reference'], 'interruption_input_start')
            self.assertEqual(result['work_cancel_limit_ms'], 500)
            self.assertNotEqual(run(10.49, timeline).get('status'), 'FAIL')
        # A confirmation from an earlier turn does not hide the one that counts.
        self.assertEqual(run(10.588, confirm(9000) + confirm(10582))['speech_confirmed_ms'], 582)
        # Core V1: a stray proposal (echo, or a backchannel) just before an early
        # cancel is not the confirmation and cannot hide it.
        for stray in ([proposal(10290)], [proposal(10290), classified(10291, 'backchannel')]):
            result = run(10.3, stray + confirm(10582))
            self.assertEqual(result['speech_confirmed_ms'], 582)
            self.assertEqual(result.get('logical_cancel_error'), 'WorkCancelledBeforeSpeechConfirmed')
            self.assertNotEqual(run(10.588, stray + confirm(10582)).get('status'), 'FAIL')
        # Core V1b: a proposal stamped while the classification is pending does
        # not move the confirmation. Real proposal 450, classified at 598
        # (148 ms later), cancel at 600: 150 ms after confirmation, a fail,
        # with or without a stray proposal at 580.
        slow = [proposal(10450), classified(10598, latency=148)]
        for timeline in (slow, [proposal(10450), proposal(10580), classified(10598, latency=148)]):
            result = run(10.6, timeline)
            self.assertEqual(result['speech_confirmed_ms'], 450)
            self.assertEqual(result.get('logical_cancel_error'), 'OriginalWorkCancellationDeadlineExceeded')
        # A classification with no latency, or whose turn opened before the
        # client's start, is not used: the 500 ms rule applies.
        for timeline in ([proposal(10582), classified(10583, latency=None)],
                         [proposal(10582), classified(10583, latency=700)]):
            result = run(10.588, timeline)
            self.assertIsNone(result['speech_confirmed_ms'])
            self.assertEqual(result['work_cancel_reference'], 'interruption_input_start')
            self.assertEqual(result.get('status'), 'FAIL')
        # Core V2: receipt-to-confirmation is reported from the same
        # classification, and never changes the grade.
        received = [proposal(10582), dict(classified(10583), provider_receipt_age_ms=9)]
        result = run(10.588, received)
        self.assertEqual(result['speech_confirmed_ms'], 582)
        self.assertAlmostEqual(result['provider_receipt_to_confirmation_ms'], 8, places=3)
        self.assertNotEqual(result.get('status'), 'FAIL')
        self.assertIsNone(run(10.588, confirm(10582))['provider_receipt_to_confirmation_ms'])

        # A control-only interruption (no clip) keeps the 500 ms rule even if a
        # start-of-turn stage happens to be present.
        result = run(10.588, confirm(10582), pcm=None)
        self.assertEqual(result.get('status'), 'FAIL')
        self.assertEqual(result['work_cancel_reference'], 'interruption_input_start')


    def test_a_long_session_keeps_the_interrupting_turns_stages(self):
        # Core V3: the capture kept the first 240 stages and dropped later ones.
        capture = paired.Capture()
        capture.started = paired.time.monotonic() - 1
        for _ in range(300):
            capture.note_interruption_stage('pipeline.InterimTranscriptionFrame', {})
        capture.note_interruption_stage(paired.CLASSIFICATION_STAGE, {'classification': 'stop_command'})
        self.assertEqual(len(capture.interruption_timeline), paired.TIMELINE_LIMIT)
        self.assertEqual(capture.interruption_timeline[-1]['stage'], paired.CLASSIFICATION_STAGE)
    def test_inbound_delay_is_only_transport_delay(self):
        import struct

        def clip(lead_ms=0, quiet_level=0):
            lead = struct.pack(f'<{lead_ms * 16}h', *([quiet_level] * (lead_ms * 16)))
            return lead + struct.pack('<32000h', *([8000] * 32000))

        def ingress(timeline, pcm):
            capture = paired.Capture()
            capture.started, capture.interrupt_at = 0, 10
            capture.interruption_timeline = [{'stage': paired.INPUT_ONSET_STAGE, 'from_input_start_ms': ms}
                                             for ms in timeline]
            return paired.interruption_ingress_ms(capture, pcm)

        self.assertEqual(ingress([10058], clip()), 58)
        self.assertEqual(ingress([9000, 10058], clip()), 58)
        for quiet_level in (0, 500):
            self.assertEqual(ingress([10258], clip(lead_ms=200, quiet_level=quiet_level)), 58)
        for timeline in ([], [9000], [10000 + paired.MAX_ACCEPTED_INGRESS_MS + 1]):
            self.assertIsNone(ingress(timeline, clip()))
        self.assertIsNone(ingress([10058], bytes(64000)))
        self.assertIsNone(ingress([10058], None))

    def test_receiver_cutoff_still_runs_from_the_clients_start(self):
        import struct
        capture = paired.Capture()
        capture.started, capture.interrupt_at, capture.interrupted_reply = 0, 10, 7
        capture.speech_by_reply[7] = 10.536
        capture.original_token_cancelled_at = 10.1
        capture.interruption_timeline = [{'stage': paired.INPUT_ONSET_STAGE, 'from_input_start_ms': 10058}]
        result = paired.interruption_cutoff_observations(capture, struct.pack('<32000h', *([8000] * 32000)))
        self.assertEqual(result.get('status'), 'FAIL')
        self.assertEqual(result['error_type'], 'OriginalReplyCutoffExceeded')
        self.assertEqual(result['cutoff_reference'], 'interruption_input_start')

    def test_sdk_error_diagnostics_retain_no_provider_body(self):
        from loguru import logger
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'diagnostics.json'
            handler = paired.SanitizedDiagnostics(output)
            try:
                logger.error('RuntimeError anthropic timeout secret-body-not-for-artifact')
                content = output.read_text()
                self.assertIn('RuntimeError', content)
                self.assertIn('anthropic', content)
                self.assertNotIn('secret-body-not-for-artifact', content)
            finally:
                logger.remove(handler.loguru_sink)

    def env(self):
        return dict(GRAVITRE_VOICE_ISOLATED='1', SUPABASE_URL=paired.TARGET,
            E2E_SUPABASE_ALLOWED_URL=paired.TARGET, ANTHROPIC_API_KEY='offline',
            DEEPGRAM_API_KEY='offline', ELEVENLABS_API_KEY='offline',
            SUPABASE_SERVICE_ROLE_KEY='offline', PLATFORM_LIVE_BEARER_TOKEN='offline',
            ISOLATED_CONVERSATION_TEST_ORG_ID='org', ISOLATED_CONVERSATION_TEST_USER_ID='actor')

    def test_production_target_refused_before_any_client(self):
        env = self.env()
        env['SUPABASE_URL'] = 'https://production.supabase.co'
        with self.assertRaises(ValueError): paired.guard(env)

    def test_allowlist_must_match(self):
        env = self.env()
        env.pop('E2E_SUPABASE_ALLOWED_URL')
        with self.assertRaises(ValueError): paired.guard(env)

    def test_explicit_isolation_required(self):
        env = self.env()
        env['GRAVITRE_VOICE_ISOLATED'] = '0'
        with self.assertRaises(ValueError): paired.guard(env)

    def test_exact_acceptance_config(self):
        paired.guard(self.env())

    def test_silence_is_not_first_speech(self):
        capture = paired.Capture()
        capture.started = 1
        capture.audio(bytes(960))
        self.assertIsNone(capture.first)

    def test_pinned_recording_rejects_changed_pcm(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.wav'
            original = bytes(640)
            paired.wav(path, original, 16000)
            digest = hashlib.sha256(original).hexdigest()
            self.assertEqual(paired.verified_fixture(path, digest), original)
            paired.wav(path, b'\x01\x00' * 320, 16000)
            with self.assertRaises(ValueError):
                paired.verified_fixture(path, digest)

    def test_cancel_requires_a_final_stt_transcript(self):
        capture = paired.Capture()
        with patch('app.services.spoken_write_approval.classify_spoken_write_approval',
                   return_value=SimpleNamespace(decision='reject', invoke_allowed=False)) as classify:
            capture.event({'type': 'transcript', 'text': 'Cancel it. Do not send anything.', 'final': False})
            self.assertFalse(capture.cancel_recognized)
            classify.assert_not_called()
            capture.event({'type': 'transcript', 'text': 'Cancel it. Do not send anything.', 'final': True})
            self.assertTrue(capture.cancel_recognized)
            classify.assert_called_once_with('Cancel it. Do not send anything.')


class CompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_work_cancel_observation_uses_original_token_during_input(self):
        await self._assert_work_cancel_observation(wait_after_cancel=True)

    async def test_immediate_control_keeps_already_cancelled_token_observation(self):
        await self._assert_work_cancel_observation(wait_after_cancel=False)

    async def _assert_work_cancel_observation(self, *, wait_after_cancel):
        from app.services.turn_cancellation import TurnCancellation
        token = TurnCancellation()
        capture = paired.Capture()
        capture.first = time.monotonic()
        capture.voice_session = SimpleNamespace(turn_cancellation=token)
        started, release = threading.Event(), threading.Event()

        def probe_run(original):
            self.assertIs(original, token)
            started.set()
            if not release.wait(5):
                raise TimeoutError('test probe release')
            return {}

        capture.probe = SimpleNamespace(started=started, release=release, run=probe_run)
        async def send():
            token.cancel('spoken_cancel')
            # The next generation cannot replace which token was observed.
            capture.voice_session.turn_cancellation = TurnCancellation()
            if wait_after_cancel:
                await asyncio.sleep(.02)

        running = asyncio.create_task(asyncio.Event().wait())
        try:
            await asyncio.wait_for(capture.interrupt(send, running), 2)
            self.assertIsNotNone(capture.original_token_cancelled_at)
            self.assertGreaterEqual(capture.original_token_cancelled_at, capture.interrupt_at)
            self.assertLess(capture.original_token_cancelled_at - capture.interrupt_at, .5)
            self.assertFalse(capture.voice_session.turn_cancellation.cancelled)
        finally:
            release.set()
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    async def test_backchannel_snapshot_precedes_disconnect_and_preserves_real_cancellation(self):
        from app.services.turn_cancellation import TurnCancellation
        for cancelled_before_completion in (False, True):
            with self.subTest(cancelled_before_completion=cancelled_before_completion):
                capture = paired.Capture()
                capture.scenario = 'backchannel'
                token = TurnCancellation()
                capture.backchannel_original_token = token
                if cancelled_before_completion:
                    token.cancel('true_interrupt')
                capture.first = capture.last = time.monotonic() - 10
                capture.event({'type': 'bot-llm-stopped'})
                capture.event({'type': 'assistant_turn.complete'})
                capture.event({'type': 'bot-stopped-speaking'})
                running = asyncio.create_task(asyncio.Event().wait())
                try:
                    await asyncio.wait_for(capture.settle(running), .5)
                    self.assertIs(capture.backchannel_cancelled_at_completion, cancelled_before_completion)
                    token.cancel('rtc_disconnect')
                    self.assertTrue(token.cancelled)
                    self.assertIs(capture.backchannel_cancelled_at_completion, cancelled_before_completion)
                finally:
                    running.cancel()
                    await asyncio.gather(running, return_exceptions=True)

    async def test_filler_silence_without_completion_does_not_finish(self):
        capture = paired.Capture()
        capture.first = time.monotonic() - 10
        capture.last = capture.first
        running = asyncio.create_task(asyncio.Event().wait())
        settling = asyncio.create_task(capture.settle(running))
        try:
            await asyncio.sleep(.02)
            self.assertFalse(settling.done())
            capture.event({'type': 'bot-llm-stopped'})
            capture.event({'type': 'assistant_turn.complete'})
            capture.event({'type': 'bot-stopped-speaking'})
            await asyncio.wait_for(settling, .5)
        finally:
            running.cancel()
            settling.cancel()
            await asyncio.gather(running, settling, return_exceptions=True)

    async def test_ack_stop_before_turn_completion_cannot_end_final_capture(self):
        capture = paired.Capture()
        capture.first = capture.last = time.monotonic() - 10
        capture.event({'type': 'bot-llm-stopped'})
        capture.event({'type': 'bot-stopped-speaking'})
        capture.event({'type': 'assistant_turn.complete'})
        running = asyncio.create_task(asyncio.Event().wait())
        settling = asyncio.create_task(capture.settle(running))
        try:
            await asyncio.sleep(.02)
            self.assertFalse(settling.done())
            capture.event({'type': 'bot-stopped-speaking'})
            await asyncio.wait_for(settling, .5)
        finally:
            running.cancel()
            settling.cancel()
            await asyncio.gather(running, settling, return_exceptions=True)

    async def test_error_diagnostics_do_not_retain_message_body(self):
        capture = paired.Capture()
        capture.event({'type': 'error', 'message': 'private-body anthropic 401'})
        self.assertEqual(capture.errors[0]['categories'], ['anthropic', '401'])
        self.assertNotIn('private-body', str(capture.errors))


if __name__ == '__main__': unittest.main()


class TurnLatencyBreakdownTests(unittest.TestCase):
    def test_keeps_only_numbers_and_short_labels_from_turn_traces(self):
        rows = [
            {"action": "runtime.turn_latency.critical_path", "metadata": {
                "tier": "deep", "stage_durations_ms": {"durable_context_ms": 412, "flag": True, "note": "x"},
                "extra": {"first_audio_kind": "filler", "speculative_outcome": "q" * 99}}},
            {"action": "voice.slo.metric_a", "metadata": {"stage_durations_ms": {"a": 1}}},
        ]
        turns = paired.turn_latency_breakdown(rows)
        self.assertEqual(turns, [{"stage_durations_ms": {"durable_context_ms": 412},
                                  "tier": "deep", "first_audio_kind": "filler"}])

    def test_missing_or_malformed_metadata_yields_an_empty_breakdown(self):
        rows = [{"action": "runtime.turn_latency.critical_path", "metadata": "not a dict"}]
        self.assertEqual(paired.turn_latency_breakdown(rows), [{"stage_durations_ms": {}}])


_summary_spec = importlib.util.spec_from_file_location(
    'voice_log_summary', Path(__file__).resolve().parents[1] / 'scripts/voice_acceptance_log_summary.py')
voice_log_summary = importlib.util.module_from_spec(_summary_spec)
_summary_spec.loader.exec_module(voice_log_summary)


class LogSummaryTests(unittest.TestCase):
    def test_summary_keeps_codes_and_timings_and_drops_text(self):
        trial = {
            'engine': 'livekit', 'scenario': 'spoken_cancel', 'status': 'FAIL',
            'error_type': 'OriginalReplyCutoffExceeded',
            'logical_cancel_error': 'OriginalWorkCancellationDeadlineExceeded',
            'first_speech_from_input_end_ms': 2366.04,
            'synthetic_output_transcript': 'private words',
            'conversation_id': 'c-1', 'output_pcm_sha256': 'ab' * 32,
            'interruption_timeline': [{'stage': 'pipeline.InterruptionFrame', 'from_input_start_ms': 754.23, 'characters': 9}],
            'independent_audit': {'row_ids': ['r1'], 'turn_latency': [
                {'stage_durations_ms': {'model_ttft_ms': 812.4, 'brain.route_ready': 40, 'bad key!': 1, 'note': 'x'},
                 'tier': 'deep', 'first_audio_kind': 'has spaces'}]},
            'interruption_input_start_ms': 700.0, 'received_original_reply_cutoff_ms': 610.5,
        }
        row = voice_log_summary.summarize_trial(trial)
        self.assertEqual(row['errors'], ['OriginalReplyCutoffExceeded', 'OriginalWorkCancellationDeadlineExceeded'])
        self.assertEqual(row['interruption_timeline'], [{'stage': 'pipeline.InterruptionFrame', 'ms': 754.2}])
        self.assertEqual(row['turn_latency'], [{'model_ttft_ms': 812.4, 'brain.route_ready': 40.0, 'tier': 'deep'}])
        self.assertEqual(row['cancel'], {'interruption_input_start_ms': 700.0, 'received_original_reply_cutoff_ms': 610.5})
        self.assertEqual(row['from_cancel_start'], [{'stage': 'pipeline.InterruptionFrame', 'ms': 54.2}])
        self.assertIs(row['answer_points_at_text'], False)
        text = repr(row)
        for private in ('private words', 'c-1', 'ab' * 32, 'r1', 'characters', 'has spaces'):
            self.assertNotIn(private, text)

    def test_summary_reads_each_repetition(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rep in (1, 2):
                d = Path(tmp) / f'repetition-{rep}' / 'voice'
                d.mkdir(parents=True)
                (d / 'manifest.json').write_text('{"trials": [{"engine": "pipecat", "scenario": "baseline", "status": "PASS"}]}')
            rows = voice_log_summary.summarize(Path(tmp))
        self.assertEqual([r['repetition'] for r in rows], ['repetition-1', 'repetition-2'])


class NativeLogSummaryTests(unittest.TestCase):
    # Core review 2026-12-19: the native arm failed 3 of 3 in three paid runs
    # and the job log showed only PASS/FAIL. Codes and counts only.
    def test_native_trials_print_codes_and_counts_never_ids(self):
        trial = {
            'engine': 'livekit', 'scenario': 'approve', 'status': 'FAIL',
            'error_type': 'AssertionError', 'check': 'approval_replay_no_duplicate',
            'conversation_id': 'conv-secret', 'staged_pending_type': 'create_assignment',
            'staged_pending_status': 'awaiting_confirm', 'staged_without_write': True,
            'new_job_ids': ['job-secret-1'], 'approved_pending_status': 'executed',
            'approved_effects': 1, 'independent_write_audit_ids': ['audit-secret'],
        }
        row = voice_log_summary.summarize_native_trial(trial)
        self.assertEqual(row['check'], 'approval_replay_no_duplicate')
        self.assertEqual(row['staged_pending_status'], 'awaiting_confirm')
        self.assertEqual(row['new_job_count'], 1)
        self.assertEqual(row['write_audit_count'], 1)
        self.assertEqual(row['approved_effects'], 1)
        self.assertIsNone(row['duplicate_effects'])
        for private in ('conv-secret', 'job-secret-1', 'audit-secret'):
            self.assertNotIn(private, repr(row))

    def test_free_text_in_a_code_field_is_dropped(self):
        row = voice_log_summary.summarize_native_trial(
            {'error_type': 'Assertion failed: private words', 'staged_pending_type': 'has spaces'})
        self.assertIsNone(row['error_type'])
        self.assertIsNone(row['staged_pending_type'])

    def test_startup_failure_keeps_class_status_and_frames_only(self):
        row = voice_log_summary.summarize_startup_failure({
            'status': 'FAIL', 'error_type': 'HTTPStatusError', 'http_status': 403,
            'frames': [{'file': 'voice_native_assignment_live.py', 'line': 99, 'function': 'speak'},
                       {'file': '/home/runner/private path/x.py', 'line': 'n', 'function': 'not code!'}],
        })
        self.assertEqual(row['error_type'], 'HTTPStatusError')
        self.assertEqual(row['http_status'], 403)
        self.assertEqual(row['frames'][0], {'file': 'voice_native_assignment_live.py', 'line': 99, 'function': 'speak'})
        self.assertEqual(row['frames'][1], {'file': None, 'line': None, 'function': None})

    def test_native_summary_reads_each_repetition_and_startup_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            one = Path(tmp) / 'repetition-1' / 'native'
            one.mkdir(parents=True)
            (one / 'manifest.json').write_text('{"trials": [{"engine": "pipecat", "scenario": "cancel", "status": "PASS", "check": "done"}]}')
            two = Path(tmp) / 'repetition-2' / 'native'
            two.mkdir(parents=True)
            (two / 'startup-failure.json').write_text('{"status": "FAIL", "error_type": "KeyError", "frames": []}')
            rows = voice_log_summary.summarize_native(Path(tmp))
        self.assertEqual([(label, r['repetition']) for label, r in rows],
                         [('NATIVE_TRIAL_SUMMARY', 'repetition-1'), ('NATIVE_STARTUP_FAILURE', 'repetition-2')])
        self.assertEqual(rows[0][1]['check'], 'done')
        self.assertEqual(rows[1][1]['error_type'], 'KeyError')

    def test_the_native_script_records_a_check_code_before_every_assertion(self):
        source = (Path(__file__).resolve().parents[1] / 'scripts/voice_native_assignment_live.py').read_text()
        body = source[source.index("row['check'] = 'stage_turn'"):source.index("row['check'] = 'done'")]
        checks = [line.split("'")[3] for line in body.splitlines() if "row['check'] = '" in line]
        self.assertEqual(len(checks), len(set(checks)))
        for code in checks:
            self.assertRegex(code, r'^[a-z][a-z_]{0,63}$')
        self.assertEqual(body.count('raise AssertionError'), 7)


class IndependentAuditQueryTests(unittest.TestCase):
    def test_audit_read_is_filtered_by_conversation_in_the_query(self):
        calls = []

        class _Q:
            def __getattr__(self, name):
                def _call(*args):
                    calls.append((name, args))
                    return self
                return _call

            def execute(self):
                return SimpleNamespace(data=[{'id': 'a1', 'action': 'x', 'resource_id': 'c-1', 'metadata': {}},
                                             {'id': 'a2', 'action': 'x', 'resource_id': 'other', 'metadata': {}}])

        client = SimpleNamespace(table=lambda _name: _Q())
        result = paired.independent_audit(client, 'org-1', 'c-1', '2026-01-01T00:00:00Z')
        self.assertIn(('eq', ('resource_id', 'c-1')), calls)
        self.assertEqual(result['row_ids'], ['a1'])


class AnswerPointsAtTextTests(unittest.TestCase):
    def test_only_a_flag_is_kept_for_answers_that_point_at_text(self):
        row = voice_log_summary.summarize_trial(
            {'synthetic_output_transcript': "Already done, the warmer version is in my previous message."})
        self.assertIs(row['answer_points_at_text'], True)
        self.assertEqual(row['answer_pointer_kinds'], ['already_done', 'previous_message'])
        self.assertEqual(row['answer_words'], 10)
        self.assertNotIn('warmer', repr(row))
