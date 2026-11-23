import tempfile
import unittest
from pathlib import Path
from lp_autodev.lock import RunnerLock

class LockTests(unittest.TestCase):
    def test_second_controller_cannot_run(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"state.db"
            with RunnerLock(p):
                with self.assertRaises(RuntimeError):
                    with RunnerLock(p):
                        pass