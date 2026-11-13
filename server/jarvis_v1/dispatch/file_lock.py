"""Exclusive lock for two fake worker processes. It does not change TaskQueue."""
from __future__ import annotations

import os

import msvcrt


class ProcessLock:
    def __init__(self, path):
        self.path = str(path)
        self._handle = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._handle = open(self.path, "a+b")
        if os.path.getsize(self.path) == 0:
            self._handle.write(b"\0")
            self._handle.flush()
        self._handle.seek(0)
        msvcrt.locking(self._handle.fileno(), msvcrt.LK_LOCK, 1)
        return self

    def __exit__(self, exc_type, exc, tb):
        self._handle.seek(0)
        msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
        self._handle.close()
        return False
