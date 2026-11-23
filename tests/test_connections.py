import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lp_autodev.connections import github_clone_url, validate_chat_url
from lp_autodev.engine import ClaudeEngine
from lp_autodev.storage import Store


class ConnectionsTests(unittest.TestCase):
    def test_chat_links_are_reference_only_and_restricted(self):
        self.assertEqual(validate_chat_url('https://chatgpt.com/c/123'), 'https://chatgpt.com/c/123')
        self.assertEqual(validate_chat_url('https://claude.ai/chat/abcd'), 'https://claude.ai/chat/abcd')
        for url in ('http://chatgpt.com/c/1', 'https://attacker.test/c/1',
                    'https://chatgpt.com.attacker.test/c/1', 'file:///etc/passwd',
                    'https://example.com@evil.test/', 'https://chatgpt.com:8080/c/1'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_chat_url(url)

    def test_github_clone_url_never_contains_credentials(self):
        self.assertEqual(github_clone_url('https://github.com/surajsingh5803/LP-AutoDev'),
                         'https://github.com/surajsingh5803/LP-AutoDev.git')
        for url in ('git@github.com:owner/repo', 'https://user:token@github.com/x/y',
                    'https://evil.test/owner/repo', 'https://github.com/o/r?token=x'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                github_clone_url(url)

    def test_store_migrates_existing_project_with_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.db'
            import sqlite3
            db = sqlite3.connect(path)
            db.execute('CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, repo_path TEXT NOT NULL, goal TEXT NOT NULL, state TEXT NOT NULL DEFAULT \'active\', verify_json TEXT NOT NULL DEFAULT \'[]\', max_cycles INTEGER NOT NULL DEFAULT 30, cycles INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)')
            db.commit(); db.close()
            s = Store(path)
            try:
                self.assertIn('provider', {r[1] for r in s.conn.execute('PRAGMA table_info(projects)')})
                self.assertIn('chat_url', {r[1] for r in s.conn.execute('PRAGMA table_info(projects)')})
                repo = Path(temp) / 'repo'; repo.mkdir(); (repo/'.git').mkdir()
                pid = s.add_project('Test', str(repo), 'Build something', provider='claude', chat_url='https://claude.ai/chat/1')
                self.assertEqual(s.project(pid)['provider'], 'claude')
                self.assertEqual(s.project(pid)['chat_url'], 'https://claude.ai/chat/1')
            finally:
                s.close()

    @unittest.skipIf(os.name == 'nt', 'Fake Claude CLI uses POSIX shebang')
    def test_claude_cli_returns_validated_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            script = root/'fake-claude'
            script.write_text('#!/usr/bin/env python3\nimport json,sys\nprompt=sys.stdin.read()\nassert "task details" in sys.argv[-1]\nassert "bounded" in prompt\nprint(json.dumps({"type":"result", "is_error":False, "result":"finished"}))\n')
            script.chmod(0o755)
            engine = ClaudeEngine(str(script))
            result = engine.execute(str(root), 'bounded task details')
            self.assertTrue(result.completed, result.error)
            self.assertEqual(result.text, 'finished')


if __name__ == '__main__':
    unittest.main()