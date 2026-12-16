"""Execute QA07 credential gates without network access or real credentials."""
import json
import os
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
loader = run_path(str(ROOT / 'scripts/build-canonical-workflows.py'))['load']


class QA07Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = loader(ROOT / '.github/workflows/qa-07-browser-product.yml')['jobs']

    def test_navigation_exports_only_validated_acceptance_configuration(self):
        step = next(s for s in self.jobs['navigation_e2e__navigation-click-through']['steps']
                    if s.get('name') == 'Prepare navigation E2E environment')
        self.assertEqual(step['run'].strip(), 'python scripts/qa07_navigation_environment.py')
        self.assertTrue(all('secrets.E2E_SUPABASE_' in value or 'vars.E2E_SUPABASE_ALLOWED_URL' in value
                            for value in step['env'].values()))
        valid = {key: 'synthetic-secret-' + key for key in step['env']}
        valid['E2E_SUPABASE_URL'] = valid['E2E_SUPABASE_ALLOWED_URL'] = 'https://aadnwmjzrmbvadszroqt.supabase.co'
        cases = [('valid', {}, True)]
        cases += [(key, {key: ''}, False) for key in valid]
        cases += [
            ('production', {'E2E_SUPABASE_URL': 'https://production.invalid'}, False),
            ('allowlist', {'E2E_SUPABASE_ALLOWED_URL': 'https://other.invalid'}, False),
            ('query', {'E2E_SUPABASE_URL': valid['E2E_SUPABASE_URL'] + '?x=1'}, False),
            ('newline', {'E2E_SUPABASE_ANON_KEY': 'secret\nE2E_SKIP_FIXTURE_SEED=1'}, False),
        ]
        for name, override, success in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / 'env'
                env = {**os.environ, **valid, **override, 'GITHUB_ENV': str(output)}
                result = subprocess.run([sys.executable, 'scripts/qa07_navigation_environment.py'],
                                        cwd=ROOT, env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode == 0, success, result.stderr)
                for value in valid.values():
                    self.assertNotIn(value, result.stdout + result.stderr)
                if success:
                    exported = output.read_text()
                    self.assertIn('E2E_SKIP_FIXTURE_SEED=0\n', exported)
                    self.assertIn('SUPABASE_URL=' + valid['E2E_SUPABASE_URL'], exported)
                    self.assertNotIn('NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY', exported)
                else:
                    self.assertFalse(output.exists(), 'A rejected configuration must export nothing')

    def test_click_audit_missing_credentials_fails_before_bootstrap(self):
        job = self.jobs['authenticated_click_audit__deep-surface-click-audit']
        step = next(s for s in job['steps'] if s.get('id') == 'auth')
        keys = ('SUPABASE_URL', 'SUPABASE_SERVICE_ROLE_KEY', 'SUPABASE_ANON_KEY')
        for missing in keys:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as directory:
                env = {**os.environ, **{k: 'synthetic-secret' for k in keys}, missing: '',
                       'GITHUB_OUTPUT': str(Path(directory) / 'output')}
                # An empty cwd also proves the bootstrap script is never invoked.
                result = subprocess.run(['bash', '-c', step['run']], cwd=directory,
                                        env=env, capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('NOT RUN', result.stderr)
                self.assertNotIn('synthetic-secret', result.stdout + result.stderr)
                self.assertFalse(Path(env['GITHUB_OUTPUT']).exists())

    def test_authenticated_jobs_keep_environment_and_source_boundaries(self):
        for job_id, environment in (
            ('navigation_e2e__navigation-click-through', 'acceptance'),
            ('authenticated_click_audit__deep-surface-click-audit', 'production'),
            ('release1_authenticated_smoke__authenticated', 'production'),
            ('release1_authenticated_network_audit__network-credential-audit', 'production'),
            ('release1_deployed_browser_credentials__browser-runtime', 'production'),
        ):
            with self.subTest(job=job_id):
                job = self.jobs[job_id]
                self.assertEqual(job['environment'], environment)
                self.assertEqual(job['permissions'], {'contents': 'read'})
                self.assertIn('needs.dispatch_contract.result == \'success\'', job['if'])
        router = run_path(str(ROOT / 'scripts/route-workflow-event.py'))
        records = json.loads((ROOT / 'docs/delivery/master-qa-workflow-replacement-parity.json').read_text())['sources']
        for fork in (False, True):
            event = {'repository': {'full_name': router['REPOSITORY']}, 'action': 'synchronize',
                     'pull_request': {'base': {'ref': 'main'}, 'head': {'repo': {'fork': fork}}}}
            selected = router['select'](records, '07-browser-product', 'pull_request', event,
                                        ['.github/workflows/qa-07-browser-product.yml'])['selected']
            self.assertEqual(set(selected), {'browser-fallback-recovery-certification',
                                            'conversational-product-acceptance', 'pr605-route-inventory'})


if __name__ == '__main__':
    unittest.main()
