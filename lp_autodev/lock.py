"""Cross-platform local single-runner lock; protects against concurrent controllers."""
from pathlib import Path


class RunnerLock:
    def __init__(self, filename):
        self.filename=Path(str(filename)+".runner.lock")
        self.f=None

    def __enter__(self):
        self.filename.parent.mkdir(parents=True, exist_ok=True)
        self.f=open(self.filename,"a+b")
        self.f.seek(0)
        self.f.write(b"0")
        self.f.flush()
        self.f.seek(0)
        try:
            import fcntl
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            try:
                import msvcrt
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                self.f.close()
                raise RuntimeError("Another LP AutoDev controller is running")
        except BlockingIOError:
            self.f.close()
            raise RuntimeError("Another LP AutoDev controller is running")
        return self

    def __exit__(self, *args):
        if not self.f:
            return
        self.f.seek(0)
        try:
            import fcntl
            fcntl.flock(self.f,fcntl.LOCK_UN)
        except ImportError:
            import msvcrt
            msvcrt.locking(self.f.fileno(),msvcrt.LK_UNLCK,1)
        self.f.close()