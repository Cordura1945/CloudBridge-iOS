"""A folder on the server as source or destination. Used by the automated tests
with synthetic files, and usable for server-side storage (e.g. a mounted disk)."""
from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

from .base import Destination, FetchHandle, FetchPhase, LoginResult, ProviderError, Source


class _CopyHandle(FetchHandle):
    def __init__(self, files: list[tuple[Path, Path]], delay: float, log: Callable[[str], None]):
        self._files = files
        self._delay = delay
        self._log = log
        self._go = threading.Event()
        self._go.set()
        self._stop = False
        self._paused = False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self) -> None:
        for src, dst in self._files:
            if self._stop:
                return
            self._go.wait()
            if dst.exists() and dst.stat().st_size == src.stat().st_size:
                continue  # same rule as icloudpd: name + size already present
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = dst.with_name(dst.name + ".part")
            shutil.copyfile(src, part)
            os.replace(part, dst)
            st = src.stat()
            os.utime(dst, (st.st_atime, st.st_mtime))
            self._log(f"Downloaded {dst}")
            if self._delay:
                time.sleep(self._delay)

    def pause(self) -> None:
        self._paused = True
        self._go.clear()

    def resume(self) -> None:
        self._paused = False
        self._go.set()

    def stop(self) -> None:
        self._stop = True
        self._go.set()
        self._t.join(10)

    def running(self) -> bool:
        return self._t.is_alive()

    def is_paused(self) -> bool:
        return self._paused


class LocalFolder(Source, Destination):
    kind = "local"
    display_name = "Server-Ordner"
    roles = ("source", "destination")
    login_fields = ()

    @property
    def root(self) -> Path:
        return Path(self.account["username"])

    def login(self, fields: dict) -> LoginResult:
        if not self.root.is_dir():
            return LoginResult("error", f"Ordner {self.root} existiert nicht")
        return LoginResult("connected", "Ordner verfügbar")

    def check(self) -> LoginResult:
        return self.login({})

    def disconnect(self) -> None:
        pass  # never touch the folder itself

    def usage(self) -> dict | None:
        u = shutil.disk_usage(self.root)
        return {"total": u.total, "used": u.used, "free": u.free}

    def browse(self, path: str) -> list[dict]:
        base = self._resolve(path)
        out = []
        for p in sorted(base.iterdir()):
            out.append({"name": p.name, "is_dir": p.is_dir(), "size": None if p.is_dir() else p.stat().st_size})
        return out

    def _resolve(self, rel: str) -> Path:
        p = (self.root / rel.lstrip("/")).resolve()
        if p != self.root.resolve() and self.root.resolve() not in p.parents:
            raise ProviderError("Pfad außerhalb des Ordners")
        return p

    # -- source -------------------------------------------------------------
    def albums(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir() if p.is_dir())

    def phases(self, selection: dict, organization: str) -> list[FetchPhase]:
        if selection.get("mode") == "albums":
            return [FetchPhase(a, a if organization == "albums" else "", {"folder": a}) for a in selection["albums"]]
        return [FetchPhase("Alles", "", {"folder": ""})]

    def _pairs(self, phase: FetchPhase, staging: Path) -> list[tuple[Path, Path]]:
        base = self._resolve(phase.options.get("folder", ""))
        out = []
        for p in sorted(base.rglob("*")):
            if p.is_file():
                rel = p.relative_to(base)
                out.append((p, staging / phase.subdir / rel))
        return out

    def inventory(self, phase: FetchPhase, staging: Path) -> list[str]:
        return [str(d.relative_to(staging)) for _, d in self._pairs(phase, staging)]

    def start_fetch(self, phase: FetchPhase, staging: Path, log: Callable[[str], None]) -> FetchHandle:
        delay = float(self.config.__dict__.get("test_fetch_delay", 0) or 0)
        return _CopyHandle(self._pairs(phase, staging), delay, log)

    # -- destination ------------------------------------------------------------
    def stat_size(self, remote_path: str) -> int | None:
        p = self._resolve(remote_path)
        return p.stat().st_size if p.is_file() else None

    def upload(self, local: Path, remote_path: str) -> None:
        p = self._resolve(remote_path)
        if p.exists():
            raise ProviderError("Ziel existiert bereits, wird nicht überschrieben")
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name("." + p.name + ".cbtmp")
        shutil.copyfile(local, tmp)
        # os.link fails if the target exists: never overwrites, even in a race.
        try:
            os.link(tmp, p)
        finally:
            tmp.unlink(missing_ok=True)

    def download(self, remote_path: str, local: Path) -> None:
        shutil.copyfile(self._resolve(remote_path), local)
