import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from lp_autodev.storage import Store


class DashboardHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.db = cls.root / 'state.sqlite3'
        cls.repo = cls.root / 'repo'
        cls.repo.mkdir()
        (cls.repo / '.git').mkdir()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            cls.port = sock.getsockname()[1]
        cls.base = f'http://127.0.0.1:{cls.port}'
        cls.process = subprocess.Popen(
            [sys.executable, '-m', 'lp_autodev', '--db', str(cls.db), 'dashboard', '--port', str(cls.port)],
            cwd=str(Path(__file__).resolve().parents[1]), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE)
        for _ in range(60):
            try:
                with urlopen(cls.base, timeout=1) as r:
                    cls.page = r.read().decode('utf-8')
                break
            except OSError:
                time.sleep(.05)
        else:
            cls.process.terminate()
            raise RuntimeError('Dashboard did not come up')
        mt = re.search(r'const TOKEN=("[^"\n]+")', cls.page)
        if not mt:
            raise RuntimeError('Dashboard token missing')
        cls.token = json.loads(mt.group(1))

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        try:
            cls.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.tmp.cleanup()

    def post(self, path, data, token=True, origin=None):
        hdr = {'Content-Type': 'application/json', 'Origin': origin or self.base}
        if token:
            hdr['X-LP-Token'] = self.token
        req = Request(self.base + path, data=json.dumps(data).encode(), headers=hdr, method='POST')
        try:
            with urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            return e.code, json.load(e)

    def test_01_dashboard_has_goal_and_working_controls(self):
        for expected in ['id="goal"', 'Create project &amp; start AI', 'Save project without starting',
                         'Add instruction', 'Pause after current task', 'AI execution &amp; review reports']:
            self.assertIn(expected, self.page)
        with urlopen(self.base + '/api/state') as r:
            state = json.load(r)
        self.assertEqual(state['projects'], [])
        self.assertIn('worker', state)

    def test_01_email_status_and_retry_is_not_silent(self):
        self.assertIn('id="emailStatus"',self.page)
        self.assertIn('id="retryEmail"',self.page)
        with urlopen(self.base + '/api/state') as r:
            data=json.load(r)
        self.assertIn('ready',data['email'])
        # This test environment has no email setup; retry is blocked rather than
        # reporting that delivery succeeded.
        self.assertEqual(self.post('/api/email/retry', {})[0], 400)

    def test_02_rejects_untrusted_writes(self):
        self.assertEqual(self.post('/api/projects', {'name': 'N', 'goal': 'G'}, token=False)[0], 403)
        self.assertEqual(self.post('/api/projects', {'name': 'N', 'goal': 'G'}, origin='https://evil.example')[0], 403)

    def test_03_create_edit_and_queue(self):
        status, out = self.post('/api/projects', {
            'name': 'Demo goal', 'repo_path': str(self.repo), 'goal': 'Build a demo safely',
            'checks': [], 'max_cycles': 4, 'auto_start': False})
        self.assertEqual(status, 200, out)
        self.assertIn('saved', out['message'])
        with urlopen(self.base + '/api/state') as r:
            state = json.load(r)
        pid = state['projects'][0]['id']
        self.assertEqual(state['projects'][0]['state'], 'paused')
        self.assertEqual(len(state['tasks']), 1)
        status, out = self.post(f'/api/projects/{pid}/instruction', {'prompt': 'Add accessibility tests'})
        self.assertEqual(status, 200, out)
        status, out = self.post(f'/api/projects/{pid}/goal', {'goal': 'Revised accessibility goal'})
        self.assertEqual(status, 200, out)
        status, out = self.post(f'/api/projects/{pid}/checks', {'checks': [['python', '--version']]})
        self.assertEqual(status, 200, out)
        status, out = self.post(f'/api/projects/{pid}/budget', {'max_cycles': 7})
        self.assertEqual(status, 200, out)
        with urlopen(self.base + '/api/state') as r:
            state = json.load(r)
        self.assertEqual(state['projects'][0]['goal'], 'Revised accessibility goal')
        self.assertEqual(state['projects'][0]['max_cycles'], 7)
        self.assertEqual(json.loads(state['projects'][0]['verify_json']), [['python', '--version']])
        self.assertEqual(len(state['tasks']), 2)

    def test_04_manual_confirmation(self):
        s = Store(self.db)
        try:
            p = s.projects()[0]
            aid = s.add_manual(p['id'], s.tasks(p['id'])[0]['id'], 'Enter variable', 'Add TOKEN locally')
        finally:
            s.close()
        code, _ = self.post(f'/api/manual/{aid}/resolve', {})
        self.assertEqual(code, 200)
        s = Store(self.db)
        try:
            self.assertEqual(next(x for x in s.manual_actions() if x['id'] == aid)['status'], 'resolved')
        finally:
            s.close()

    def test_05_publish_requires_new_github_clone(self):
        self.assertEqual(self.post('/api/projects', {'name':'Unsafe', 'goal':'Test',
            'repo_path':str(self.repo), 'auto_publish':True})[0], 400)

    def test_06_validation_rejects_untrusted_shell_input(self):
        self.assertEqual(self.post('/api/projects', {'name': 'Bad', 'goal': 'G', 'repo_path': str(self.repo),
                'checks': ['rm -rf /'], 'max_cycles': 4})[0], 400)
        self.assertEqual(self.post('/api/projects/1/checks', {'checks': [['']]})[0], 400)


if __name__ == '__main__':
    unittest.main()
