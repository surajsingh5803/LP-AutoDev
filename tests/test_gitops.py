import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from lp_autodev.gitops import prepare_feature_branch, publish_verified, safe_source_path


@unittest.skipUnless(shutil.which('git'), 'Git unavailable')
class GitPublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = self.root/'remote.git'
        self.seed = self.root/'seed'
        self.work = self.root/'work'
        subprocess.run(['git', 'init', '--bare', '-q', str(self.remote)], check=True)
        subprocess.run(['git', 'init', '-q', str(self.seed)], check=True)
        self.git(self.seed, 'config', 'user.name', 'Test')
        self.git(self.seed, 'config', 'user.email', 'test@example.com')
        (self.seed/'a.py').write_text('print(1)\n')
        self.git(self.seed, 'add', 'a.py')
        self.git(self.seed, 'commit', '-qm', 'Initial')
        self.git(self.seed, 'branch', '-M', 'main')
        self.git(self.seed, 'remote', 'add', 'origin', str(self.remote))
        self.git(self.seed, 'push', '-q', '-u', 'origin', 'main')
        self.git(self.remote, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.work)], check=True)
        self.git(self.work, 'config', 'user.name', 'Tester')
        self.git(self.work, 'config', 'user.email', 'test@example.com')

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def git(root, *args):
        return subprocess.run(['git', '-C', str(root), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_publish_only_feature_branch_and_no_main_changes(self):
        branch = prepare_feature_branch(str(self.work))
        (self.work/'a.py').write_text('print(2)\n')
        result = publish_verified(str(self.work), branch, 123)
        self.assertIn('Pushed', result)
        self.assertEqual(self.git(self.work, 'branch', '--show-current'), branch)
        self.assertEqual(self.git(self.remote, 'show', 'main:a.py'), 'print(1)')
        self.assertEqual(self.git(self.remote, 'show', branch+':a.py'), 'print(2)')

    def test_pre_staged_sensitive_file_blocks_publish(self):
        branch = prepare_feature_branch(str(self.work))
        (self.work/'.env').write_text('API_KEY=secret\n')
        self.git(self.work, 'add', '-f', '.env')
        (self.work/'a.py').write_text('print(3)\n')
        with self.assertRaisesRegex(RuntimeError, 'Unexpected or sensitive staged'):
            publish_verified(str(self.work), branch, 3)
        self.assertEqual(self.git(self.remote, 'show', 'main:a.py'), 'print(1)')

    def test_does_not_publish_sensitive_files_or_wrong_branch(self):
        self.assertFalse(safe_source_path('.env'))
        self.assertFalse(safe_source_path('secrets/api.py'))
        self.assertFalse(safe_source_path('id_rsa'))
        self.assertTrue(safe_source_path('src/main.py'))
        with self.assertRaises(ValueError):
            publish_verified(str(self.work), 'main', 1)
        branch = prepare_feature_branch(str(self.work))
        (self.work/'a.py').write_text('sk-proj-SECRET_IN_SOURCE\n')
        with self.assertRaisesRegex(RuntimeError, 'Potential secret'):
            publish_verified(str(self.work), branch, 2)


if __name__ == '__main__':
    unittest.main()