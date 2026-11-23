import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from lp_autodev.engine import CodexEngine

@unittest.skipIf(os.name == 'nt', 'POSIX shebang-only Codex protocol simulation')
class CodexProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        self.repo=self.path/'repo'
        self.repo.mkdir()
        self.binary=self.path/'fake-codex'

    def tearDown(self):
        self.tmp.cleanup()

    def make_bin(self, code):
        self.binary.write_text('#!'+sys.executable+'\n'+code, encoding='utf-8')
        self.binary.chmod(0o755)

    def test_waits_for_completion_event(self):
        self.make_bin('''import sys,json,time
args=sys.argv
out=args[args.index('--output-last-message')+1]
print(json.dumps({'type':'turn.started'}),flush=True)
time.sleep(.25)
print(json.dumps({'type':'turn.completed'}),flush=True)
open(out,'w').write('One complete milestone')
''')
        e=CodexEngine(str(self.binary))
        result=e.execute(str(self.repo),'Implement first milestone')
        self.assertTrue(result.completed)
        self.assertEqual(result.text,'One complete milestone')

    def test_rejects_missing_completion_event(self):
        self.make_bin('''import sys,json
print(json.dumps({'type':'turn.started'}),flush=True)
''')
        e=CodexEngine(str(self.binary))
        result=e.execute(str(self.repo),'Implement first milestone')
        self.assertFalse(result.completed)
        self.assertIn('turn.completed',result.error)

    def test_kills_hung_worker(self):
        self.make_bin('''import time
print('{"type":"turn.started"}',flush=True)
time.sleep(15)
''')
        e=CodexEngine(str(self.binary))
        result=e.call(str(self.repo),'Implement first milestone',timeout=1)
        self.assertFalse(result.completed)
        self.assertIn('timed out',result.error)

if __name__=='__main__':
    unittest.main()