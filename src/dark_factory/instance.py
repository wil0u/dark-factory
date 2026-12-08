"""OS-released application lock, including crash recovery."""

import os

from .domain import FactoryError


class InstanceLock:
    def __init__(self, path):
        self.path, self.file = path, None

    def acquire(self):
        try:
            self.file = self.path.open("a+b")
            # Reading an already locked byte is itself denied on Windows.
            if self.path.stat().st_size == 0:
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if self.file:
                self.file.close()
            self.file = None
            raise FactoryError(
                "instance_already_running", "Another Dark Factory instance owns this data directory"
            ) from exc

    def release(self):
        if self.file:
            self.file.close()
            self.file = None
