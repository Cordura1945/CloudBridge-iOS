"""iCloud Photos source, driven through icloudpd (https://github.com/icloud-photos-downloader).

icloudpd runs in its default *copy* mode. Options that delete anything are
blocked in security.assert_safe_icloudpd before any process starts.

Placeholders: after a file is uploaded and verified, the engine empties it and
re-extends it to its original size as a sparse file (no disk blocks). icloudpd's
default file match policy ("name-size-dedup-with-suffix") treats it as already
downloaded, so a rerun does not fetch it again, while disk usage stays tiny.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable

from ..procs import InteractiveProcess
from ..security import SECRETS, assert_safe_icloudpd
from .base import FetchHandle, FetchPhase, LoginResult, NeedsReauth, ProviderError, Source

PW_RE = r"password[^\n]*:\s*$"
MFA_RE = r"(two-factor|two factor|2fa|verification code|security code|enter (the )?code)[^\n]*:\s*$"
CHOICE_RE = r"(choose|select)[^\n]*:\s*$"

FOLDER_STRUCTURES = {
    "original": "{:%Y/%m/%d}",
    "year": "{:%Y}",
    "year_month": "{:%Y/%m}",
    "flat": "none",
    "albums": "none",
}

# Interactive logins waiting for a 2FA code, by account id.
_PENDING: dict[str, InteractiveProcess] = {}
_PENDING_LOCK = threading.Lock()


def _wait_quiet(proc: InteractiveProcess, seconds: float = 1.0) -> None:
    """After a prompt-like match, make sure the program is really waiting."""
    last = len(proc.output())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(seconds)
        now = len(proc.output())
        if now == last:
            return
        last = now


class ICloudPhotos(Source):
    kind = "icloud_photos"
    display_name = "iCloud Fotos"
    login_fields = (
        {"key": "password", "label": "Apple-ID-Passwort", "secure": True},
    )

    @property
    def cookie_dir(self) -> Path:
        d = self.sessions_dir / "icloudpd"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _base(self) -> list[str]:
        return [self.config.icloudpd_bin, "--username", self.account["username"],
                "--cookie-directory", str(self.cookie_dir),
                "--password-provider", "console", "--mfa-provider", "console", "--no-progress-bar"]

    def _spawn(self, extra: list[str], on_line: Callable[[str], None] | None = None) -> InteractiveProcess:
        argv = self._base() + extra
        assert_safe_icloudpd(argv)
        return InteractiveProcess(argv, on_line=on_line)

    # -- authentication ---------------------------------------------------------
    def _drive_login(self, proc: InteractiveProcess, timeout: float) -> LoginResult:
        acc = self.account["id"]
        while True:
            idx = proc.wait_for([PW_RE, MFA_RE, CHOICE_RE], timeout)
            if idx == 0:
                _wait_quiet(proc)
                pw = SECRETS.get(acc)
                if not pw:
                    proc.terminate()
                    return LoginResult("error", "Passwort erforderlich")
                proc.send_line(pw)
                continue
            if idx in (1, 2):
                _wait_quiet(proc)
                with _PENDING_LOCK:
                    old = _PENDING.pop(acc, None)
                    _PENDING[acc] = proc
                if old and old is not proc:
                    old.close()
                if idx == 1:
                    return LoginResult("needs_mfa", "Bitte den 6-stelligen Code von deinem Apple-Gerät eingeben.")
                return LoginResult("needs_input", _tail(proc.output()))
            if idx == -1:
                with _PENDING_LOCK:
                    _PENDING.pop(acc, None)
                if proc.returncode() == 0:
                    return LoginResult("connected", "Mit iCloud verbunden")
                return LoginResult("error", _explain(proc.output()))
            proc.terminate()
            return LoginResult("error", "Zeitüberschreitung bei der Anmeldung: " + _tail(proc.output()))

    def login(self, fields: dict) -> LoginResult:
        pw = (fields.get("password") or "").strip()
        if pw:
            SECRETS.put(self.account["id"], pw)
        proc = self._spawn(["--auth-only", "--directory", str(self.config.staging_dir)])
        return self._drive_login(proc, timeout=120)

    def submit_code(self, code: str) -> LoginResult:
        with _PENDING_LOCK:
            proc = _PENDING.get(self.account["id"])
        if not proc or not proc.running():
            raise ProviderError("Keine Anmeldung wartet auf einen Code. Bitte erneut anmelden.")
        proc.send_line(code.strip())
        return self._drive_login(proc, timeout=120)

    def check(self) -> LoginResult:
        proc = self._spawn(["--auth-only", "--directory", str(self.config.staging_dir)])
        res = self._drive_login(proc, timeout=120)
        if res.state == "needs_mfa":
            with _PENDING_LOCK:
                p = _PENDING.pop(self.account["id"], None)
            if p:
                p.close()
            return LoginResult("needs_reauth", "Apple verlangt eine neue Bestätigung (2FA).")
        return res

    def disconnect(self) -> None:
        with _PENDING_LOCK:
            p = _PENDING.pop(self.account["id"], None)
        if p:
            p.close()
        SECRETS.forget(self.account["id"])
        super().disconnect()

    # -- non-interactive runs (prompt answered from memory) ----------------------
    def _run_authed(self, extra: list[str], timeout: float, on_line=None) -> str:
        proc = self._spawn(extra, on_line=on_line)
        deadline = time.monotonic() + timeout
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise ProviderError("Zeitüberschreitung")
                idx = proc.wait_for([PW_RE, MFA_RE, CHOICE_RE], left)
                if idx == 0:
                    _wait_quiet(proc)
                    pw = SECRETS.get(self.account["id"])
                    if not pw:
                        raise NeedsReauth("iCloud-Sitzung abgelaufen: Passwort erneut eingeben.")
                    proc.send_line(pw)
                elif idx in (1, 2):
                    raise NeedsReauth("Apple verlangt eine neue Zwei-Faktor-Bestätigung.")
                elif idx == -1:
                    if proc.returncode() != 0:
                        raise ProviderError(_explain(proc.output()))
                    return proc.output()
                else:
                    raise ProviderError("Zeitüberschreitung")
        finally:
            proc.close()

    def albums(self) -> list[str]:
        out = self._run_authed(["--list-albums", "--directory", str(self.config.staging_dir)], timeout=300)
        names: list[str] = []
        started = False
        for line in out.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.lower().startswith("albums"):
                started = True
                continue
            if started and " INFO " not in s and " DEBUG " not in s and "password" not in s.lower():
                names.append(s)
        return names

    # -- transfer -------------------------------------------------------------
    def phases(self, selection: dict, organization: str) -> list[FetchPhase]:
        fs = FOLDER_STRUCTURES.get(organization, FOLDER_STRUCTURES["year_month"])
        mode = selection.get("mode", "library")
        if mode == "library":
            return [FetchPhase("Gesamte Mediathek", "", {"folder_structure": fs})]
        if mode == "albums":
            albums = selection.get("albums") or []
            if not albums:
                raise ProviderError("Keine Alben ausgewählt")
            return [FetchPhase(f"Album {a}", _safe_dir(a) if organization == "albums" else "",
                               {"folder_structure": fs, "album": a}) for a in albums]
        if mode == "recent":
            n = int(selection.get("count", 20))
            return [FetchPhase(f"Neueste {n}", "", {"folder_structure": fs, "recent": n})]
        if mode == "test":
            return [
                FetchPhase("Test: neueste Fotos", "", {"folder_structure": fs, "recent": int(selection.get("count", 8))}),
                FetchPhase("Test: Video", "", {"folder_structure": fs, "album": "Videos", "recent": 2}),
            ]
        raise ProviderError(f"Unbekannte Auswahl {mode}")

    def _phase_args(self, phase: FetchPhase, staging: Path) -> list[str]:
        o = phase.options
        args = ["--directory", str(staging / phase.subdir) if phase.subdir else str(staging),
                "--folder-structure", o.get("folder_structure", "{:%Y/%m}"),
                "--size", "original", "--live-photo-size", "original", "--align-raw", "as-is",
                "--file-match-policy", "name-size-dedup-with-suffix", "--log-level", "info"]
        if o.get("album"):
            args += ["--album", o["album"]]
        if o.get("recent"):
            args += ["--recent", str(int(o["recent"]))]
        return args

    def inventory(self, phase: FetchPhase, staging: Path) -> list[str]:
        out = self._run_authed(self._phase_args(phase, staging) + ["--only-print-filenames"], timeout=6 * 3600)
        root = str(staging).rstrip("/") + "/"
        paths = []
        for line in out.splitlines():
            s = line.strip()
            if s.startswith(root):
                paths.append(s[len(root):])
        return paths

    def start_fetch(self, phase: FetchPhase, staging: Path, log: Callable[[str], None]) -> FetchHandle:
        (staging / phase.subdir).mkdir(parents=True, exist_ok=True)
        proc = self._spawn(self._phase_args(phase, staging), on_line=log)
        return _IcloudpdHandle(self, proc)


class _IcloudpdHandle(FetchHandle):
    def __init__(self, provider: ICloudPhotos, proc: InteractiveProcess):
        self.provider = provider
        self.proc = proc
        self._error: str | None = None
        self._needs_reauth = False
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        while self.proc.running():
            idx = self.proc.wait_for([PW_RE, MFA_RE, CHOICE_RE], 5)
            if idx == 0:
                _wait_quiet(self.proc)
                pw = SECRETS.get(self.provider.account["id"])
                if pw:
                    self.proc.send_line(pw)
                else:
                    self._needs_reauth = True
                    self._error = "iCloud-Sitzung abgelaufen: Passwort erneut eingeben."
                    self.proc.terminate()
            elif idx in (1, 2):
                self._needs_reauth = True
                self._error = "Apple verlangt eine neue Zwei-Faktor-Bestätigung."
                self.proc.terminate()
            elif idx == -1:
                break
        if self._error is None and self.proc.returncode() not in (0, None):
            self._error = _explain(self.proc.output())

    def pause(self) -> None:
        self.proc.pause()

    def resume(self) -> None:
        self.proc.resume()

    def stop(self) -> None:
        self.proc.close()

    def running(self) -> bool:
        return self.proc.running()

    def is_paused(self) -> bool:
        return self.proc.paused

    def error(self) -> str | None:
        if self._needs_reauth:
            raise NeedsReauth(self._error or "Erneute Anmeldung erforderlich")
        return self._error


def _safe_dir(name: str) -> str:
    bad = '/\\:*?"<>|'
    out = "".join("_" if c in bad else c for c in name).strip(". ")
    return out or "Album"


def _tail(text: str, n: int = 6) -> str:
    lines = [l for l in text.splitlines() if l.strip()]
    return "\n".join(lines[-n:])


def _explain(output: str) -> str:
    low = output.lower()
    if "access_denied" in low or "advanced data protection" in low:
        return ("Zugriff verweigert. Ist 'Erweiterter Datenschutz' aktiv? Dann auf dem iPhone "
                "'Auf iCloud-Daten im Web zugreifen' einschalten.")
    if "invalid email/password" in low or "invalid password" in low:
        return "Apple-ID oder Passwort falsch."
    if "503" in low:
        return "Apple antwortet mit 503. Bitte icloudpd aktualisieren (ab v1.36.2 behoben)."
    return "icloudpd-Fehler: " + _tail(output)
