"""Exercise change selection and the required gate without GitHub or a server."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PolicyTests(unittest.TestCase):
    def classify(self, paths):
        return subprocess.run([sys.executable, str(ROOT / 'scripts/ci_policy.py'), 'classify'],
                              input=b''.join(p.encode() + b'\0' for p in paths),
                              capture_output=True, check=True).stdout.decode().strip()

    def test_docs_only(self):
        self.assertEqual(self.classify(['README.md', 'docs/HTTP.md', 'man/gin.1']), 'false')

    def test_unknown_empty_and_mixed_require_runtime(self):
        for paths in ([], ['src/gin.c'], ['README.md', 'Makefile'],
                      ['.github/workflows/ci.yml'], ['docs/fixture.c'],
                      ['README.md\nsrc/gin.c'], ['scripts/check.sh']):
            with self.subTest(paths=paths):
                self.assertEqual(self.classify(paths), 'true')

    def gate(self, runtime, states, classification="success"):
        payload = {name: {'result': result} for name, result in states.items()}
        payload['changes'] = {'result': classification, 'outputs': {'runtime': runtime}}
        return subprocess.run([sys.executable, str(ROOT / 'scripts/ci_policy.py'), 'gate'],
                              input=json.dumps(payload), text=True, capture_output=True)

    def test_gate_checks_expected_jobs(self):
        heavy = ('portable', 'compatibility', 'freebsd', 'analysis')
        for runtime in ('true', 'false'):
            expected = 'success' if runtime == 'true' else 'skipped'
            states = dict.fromkeys(heavy, expected)
            states['documentation'] = 'success'
            self.assertEqual(self.gate(runtime, states).returncode, 0)
            for name in states:
                for bad in ('failure', 'cancelled', 'skipped' if expected == 'success' else 'success'):
                    if name == 'documentation' and bad == 'success':
                        continue
                    changed = dict(states, **{name: bad})
                    self.assertNotEqual(self.gate(runtime, changed).returncode, 0)
            del states['freebsd']
            self.assertNotEqual(self.gate(runtime, states).returncode, 0)
        self.assertNotEqual(self.gate('', {}).returncode, 0)

    def test_gate_rejects_failed_classification(self):
        states = dict.fromkeys(('portable', 'compatibility', 'freebsd', 'analysis'), 'skipped')
        states['documentation'] = 'success'
        for status in ('failure', 'cancelled', 'skipped'):
            self.assertNotEqual(self.gate('false', states, status).returncode, 0)
        states['unexpected'] = 'success'
        self.assertNotEqual(self.gate('false', states).returncode, 0)

    def test_build_only_has_no_test_execution(self):
        result = subprocess.run(['make', '-n', 'check-build'], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('unittest discover', result.stdout)
        self.assertNotIn('python3 tests/', result.stdout)
        self.assertFalse(any(line.startswith('.build/test_') for line in result.stdout.splitlines()))

    def test_unit_profile_preserves_native_cases(self):
        def recipe(target):
            result = subprocess.run(['make', '-n', target], cwd=ROOT,
                                    capture_output=True, text=True, check=True)
            return Counter(line for line in result.stdout.splitlines()
                           if line.startswith(('.build/test_', 'HOT_FAULT=')))
        self.assertEqual(recipe('check-unit'), recipe('check'))

    def test_valgrind_is_local_only(self):
        local = (ROOT / 'scripts/check.sh').read_text()
        self.assertIn('sh scripts/check-valgrind.sh', local)
        for path in (ROOT / '.github/workflows').glob('*.yml'):
            self.assertNotIn('valgrind', path.read_text().lower(), str(path))
        script = (ROOT / 'scripts/check-valgrind.sh').read_text()
        self.assertIn('check-build', script)
        self.assertNotIn(' check\n', script)
        self.assertTrue(script.rstrip().endswith("'All Valgrind checks passed.'"))

    def test_workflow_retains_required_profiles_and_privileged_checks(self):
        workflow = (ROOT / '.github/workflows/ci.yml').read_text()
        jobs = set(re.findall(r'^  ([a-z][a-z0-9_-]*):$',
                              workflow.split('\njobs:\n', 1)[1], re.MULTILINE))
        self.assertEqual(jobs, {'changes', 'documentation', 'portable',
                              'compatibility', 'freebsd', 'analysis', 'gate', 'source'})
        portable = workflow.split('\n  portable:\n', 1)[1].split('\n  compatibility:\n', 1)[0]
        self.assertIn("if: matrix.cc == 'gcc'", portable)
        self.assertIn('sudo env TMPDIR="$PWD/.build/root-tests" sh scripts/check-privileged.sh', portable)
        self.assertEqual(workflow.count('sh scripts/check-privileged.sh'), 1)

    def test_gate_rejects_removed_valgrind_job(self):
        states = dict.fromkeys(('portable', 'compatibility', 'freebsd', 'analysis'), 'success')
        states.update(documentation='success', valgrind='success')
        self.assertNotEqual(self.gate('true', states).returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
