"""Process helpers.

InteractiveProcess runs a CLI inside a pseudo terminal so password and 2FA
prompts (which usually read from a TTY) can be answered from the API.
All output passes through the redactor before it is stored anywhere.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import time
from typing import Callable

from .security import REDACTOR


def run(argv: list[str], timeout: float = 600, env: dict | None = None, cwd: str | None = None) -> tuple[int, str, str]:
    """Run a command non-interactively, return (code, stdout, stderr) with secrets redacted."""
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd,
                          stdin=subprocess.DEVNULL)
    return proc.returncode, REDACTOR.redact(proc.stdout), REDACTOR.redact(proc.stderr)


class InteractiveProcess:
    def __init__(self, argv: list[str], env: dict | None = None, cwd: str | None = None,
                 on_line: Callable[[str], None] | None = None, use_pty: bool = True):
        self.argv = argv
        self.on_line = on_line
        self._buf = ""
        self._cursor = 0
        self._cond = threading.Condition()
        self._closed = False
        self.paused = False
        if use_pty:
            import pty

            self._master, slave = pty.openpty()
            self.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd,
                                         start_new_session=True, close_fds=True)
            os.close(slave)
            self._write_fd = self._master
            self._reader = threading.Thread(target=self._read_pty, daemon=True)
        else:
            self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, env=env, cwd=cwd,
                                         start_new_session=True)
            self._master = None
            self._write_fd = self.proc.stdin.fileno()
            self._reader = threading.Thread(target=self._read_pipe, daemon=True)
        self._reader.start()

    # -- reading -----------------------------------------------------------
    def _feed(self, chunk: str) -> None:
        with self._cond:
            self._buf += chunk
            if len(self._buf) > 200_000:  # keep memory bounded
                cut = len(self._buf) - 100_000
                self._buf = self._buf[cut:]
                self._cursor = max(0, self._cursor - cut)
            self._cond.notify_all()
        if self.on_line:
            for line in chunk.splitlines():
                line = line.strip()
                if line:
                    self.on_line(REDACTOR.redact(line))

    def _read_pty(self) -> None:
        while True:
            try:
                data = os.read(self._master, 4096)
            except OSError:
                break
            if not data:
                break
            self._feed(data.decode("utf-8", "replace"))
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def _read_pipe(self) -> None:
        assert self.proc.stdout is not None
        for raw in iter(lambda: self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(4096), b""):
            self._feed(raw.decode("utf-8", "replace"))
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def output(self) -> str:
        with self._cond:
            return REDACTOR.redact(self._buf)

    def wait_for(self, patterns: list[str], timeout: float) -> int | None:
        """Wait until new output matches one of the regexes. Returns its index,
        -1 if the process ended, None on timeout."""
        regs = [re.compile(p, re.I) for p in patterns]
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                new = self._buf[self._cursor:]
                for i, r in enumerate(regs):
                    m = r.search(new)
                    if m:
                        self._cursor += m.end()
                        return i
                if self._closed and self.proc.poll() is not None:
                    return -1
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._cond.wait(min(left, 0.5))

    # -- writing / control ---------------------------------------------------
    def send_line(self, text: str) -> None:
        os.write(self._write_fd, (text + "\n").encode())

    def _signal(self, sig: int) -> None:
        try:
            os.killpg(os.getpgid(self.proc.pid), sig)
        except (ProcessLookupError, PermissionError):
            pass

    def pause(self) -> None:
        if not self.paused and self.proc.poll() is None:
            self._signal(signal.SIGSTOP)
            self.paused = True

    def resume(self) -> None:
        if self.paused:
            self._signal(signal.SIGCONT)
            self.paused = False

    def terminate(self, grace: float = 10) -> None:
        if self.proc.poll() is not None:
            return
        self.resume()
        self._signal(signal.SIGTERM)
        try:
            self.proc.wait(grace)
        except subprocess.TimeoutExpired:
            self._signal(signal.SIGKILL)
            self.proc.wait(5)

    def running(self) -> bool:
        return self.proc.poll() is None

    def returncode(self) -> int | None:
        return self.proc.poll()

    def close(self) -> None:
        self.terminate()
        if self._master is not None:
            try:
                os.close(self._master)
            except OSError:
                pass
