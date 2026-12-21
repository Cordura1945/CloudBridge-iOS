"""Proton Drive destinations.

ProtonDriveCLI  – Proton's official CLI (github.com/ProtonDriveApps/sdk, MIT).
                  Preferred. Login is browser based; whether that works for a
                  headless server is verified in the first real test.
ProtonRclone    – rclone's protondrive backend (unofficial, marked deprecated by
                  rclone). Fallback with username/password/2FA login.

Both: upload never replaces an existing file (CLI: --conflict-strategy skip,
rclone: --immutable plus a pre-check). Nothing is ever deleted in Proton Drive.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath

from ..procs import InteractiveProcess, run
from ..security import REDACTOR, assert_safe_proton, assert_safe_rclone
from .base import Destination, LoginResult, NeedsReauth, ProviderError

_SIZE_KEYS = ("size", "Size", "fileSize", "totalSize", "activeRevisionSize")


def _walk_entries(obj) -> list[dict]:
    """Extract {name,size,is_dir} from a JSON listing whose exact schema is not
    documented: any dict carrying a name counts as an entry."""
    found: list[dict] = []

    def visit(o):
        if isinstance(o, dict):
            name = o.get("name") or o.get("Name")
            if isinstance(name, str):
                size = None
                for k in _SIZE_KEYS:
                    if isinstance(o.get(k), int):
                        size = o[k]
                        break
                if size is None:
                    for nested in ("activeRevision", "revision", "file"):
                        n = o.get(nested)
                        if isinstance(n, dict):
                            for k in _SIZE_KEYS:
                                if isinstance(n.get(k), int):
                                    size = n[k]
                                    break
                t = str(o.get("type") or o.get("Type") or o.get("kind") or "").lower()
                is_dir = bool(o.get("isFolder") or o.get("IsDir") or t in ("folder", "directory", "dir", "1"))
                found.append({"name": name, "size": None if is_dir else size, "is_dir": is_dir})
            for v in o.values():
                if isinstance(v, (dict, list)):
                    visit(v)
        elif isinstance(o, list):
            for v in o:
                visit(v)

    visit(obj)
    return found


class _ListingCache:
    def __init__(self, ttl: float = 600):
        self.ttl = ttl
        self._d: dict[str, tuple[float, dict[str, dict]]] = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            v = self._d.get(key)
            if v and time.monotonic() - v[0] < self.ttl:
                return v[1]
            return None

    def put(self, key: str, value: dict[str, dict]) -> None:
        with self._lock:
            self._d[key] = (time.monotonic(), value)

    def drop(self, key: str) -> None:
        with self._lock:
            self._d.pop(key, None)


_LOGINS: dict[str, InteractiveProcess] = {}


class ProtonDriveCLI(Destination):
    kind = "proton_cli"
    display_name = "Proton Drive (offizielle CLI)"
    login_fields = ()
    ROOT = "/my-files"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._cache = _ListingCache()
        self._dir_lock = threading.Lock()

    @property
    def state_dir(self) -> Path:
        d = self.sessions_dir / "proton-cli"
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        return d

    def _env(self) -> dict:
        env = dict(os.environ)
        env["PROTON_DRIVE_CACHE_DIR"] = str(self.state_dir)
        # A server has neither a desktop keychain nor libsecret. The session file
        # lives in the 0700 session folder and is deleted on disconnect (SECURITY.md).
        env["PROTON_DRIVE_CREDENTIALS_STORE"] = "unsafe_file"
        env["PROTON_DRIVE_LOG_LEVEL"] = "WARNING"
        env["HOME"] = str(self.state_dir)
        return env

    def _cmd(self, args: list[str], timeout: float = 900) -> tuple[int, str, str]:
        argv = [self.config.proton_cli_bin] + args
        assert_safe_proton(argv)
        return run(argv, timeout=timeout, env=self._env())

    def _abs(self, remote: str) -> str:
        return self.ROOT + "/" + remote.strip("/") if remote.strip("/") else self.ROOT

    # -- auth ------------------------------------------------------------------
    def login(self, fields: dict) -> LoginResult:
        old = _LOGINS.pop(self.account["id"], None)
        if old:
            old.close()
        argv = [self.config.proton_cli_bin, "auth", "login"]
        proc = InteractiveProcess(argv, env=self._env())
        idx = proc.wait_for([r"https://\S+"], 45)
        out = proc.output()
        if idx == -1:
            return self.check() if proc.returncode() == 0 else LoginResult("error", out[-600:])
        urls = re.findall(r"https://[^\s\"'<>]+", out)
        _LOGINS[self.account["id"]] = proc
        if urls:
            return LoginResult("needs_browser", "Link auf dem iPhone öffnen und bei Proton anmelden. "
                               "Danach auf 'Anmeldung prüfen' tippen.", url=urls[-1])
        return LoginResult("needs_input", out[-600:])

    def submit_code(self, code: str) -> LoginResult:
        proc = _LOGINS.get(self.account["id"])
        if proc and proc.running() and code:
            proc.send_line(code)
            proc.wait_for([r"\n"], 20)
        if proc and not proc.running():
            _LOGINS.pop(self.account["id"], None)
        return self.check()

    def check(self) -> LoginResult:
        code, out, err = self._cmd(["filesystem", "list", self.ROOT, "--json"], timeout=120)
        if code == 0:
            return LoginResult("connected", "Mit Proton Drive verbunden")
        msg = (err or out)[-400:]
        if re.search(r"(not logged|login|unauthori|401|session)", msg, re.I):
            return LoginResult("needs_reauth", "Proton-Anmeldung erforderlich")
        return LoginResult("error", msg)

    def disconnect(self) -> None:
        p = _LOGINS.pop(self.account["id"], None)
        if p:
            p.close()
        try:
            self._cmd(["auth", "logout"], timeout=60)
        except Exception:
            pass
        super().disconnect()

    # -- files -----------------------------------------------------------------
    def _listing(self, remote_dir: str, refresh: bool = False) -> dict[str, dict] | None:
        key = remote_dir.strip("/")
        if not refresh:
            hit = self._cache.get(key)
            if hit is not None:
                return hit
        code, out, err = self._cmd(["filesystem", "list", self._abs(key), "--json"], timeout=300)
        if code != 0:
            if re.search(r"(not found|does not exist|no such)", err + out, re.I):
                return None
            if re.search(r"(not logged|unauthori|401)", err + out, re.I):
                raise NeedsReauth("Proton-Anmeldung abgelaufen")
            raise ProviderError("Proton-Auflistung fehlgeschlagen: " + (err or out)[-300:])
        try:
            entries = _walk_entries(json.loads(out))
        except json.JSONDecodeError as e:
            raise ProviderError("Unerwartete Antwort der Proton CLI") from e
        result = {e["name"]: e for e in entries}
        self._cache.put(key, result)
        return result

    def browse(self, path: str) -> list[dict]:
        listing = self._listing(path, refresh=True) or {}
        return sorted(listing.values(), key=lambda e: (not e["is_dir"], e["name"].lower()))

    def stat_size(self, remote_path: str) -> int | None:
        p = PurePosixPath("/" + remote_path.strip("/"))
        listing = self._listing(str(p.parent))
        if not listing:
            return None
        e = listing.get(p.name)
        if not e or e["is_dir"]:
            return None
        if e["size"] is None:
            raise ProviderError("Proton CLI liefert keine Dateigröße; Verifikation nicht möglich")
        return e["size"]

    def invalidate(self, remote_dir: str) -> None:
        self._cache.drop(remote_dir.strip("/"))

    def _ensure_dir(self, remote_dir: str) -> None:
        parts = [x for x in remote_dir.strip("/").split("/") if x]
        with self._dir_lock:
            cur = ""
            for part in parts:
                listing = self._listing(cur) or {}
                e = listing.get(part)
                if e is None:
                    # No documented mkdir: upload an empty local folder of that name.
                    with tempfile.TemporaryDirectory() as tmp:
                        d = Path(tmp) / part
                        d.mkdir()
                        code, out, err = self._cmd(["filesystem", "upload", str(d), self._abs(cur),
                                                    "--conflict-strategy", "skip"], timeout=120)
                    if code != 0:
                        raise ProviderError(f"Ordner {part} konnte nicht angelegt werden: {(err or out)[-300:]}")
                    self._cache.drop(cur)
                elif not e["is_dir"]:
                    raise ProviderError(f"{cur}/{part} ist eine Datei, kein Ordner")
                cur = f"{cur}/{part}" if cur else part

    def upload(self, local: Path, remote_path: str) -> None:
        p = PurePosixPath("/" + remote_path.strip("/"))
        self._ensure_dir(str(p.parent))
        with tempfile.TemporaryDirectory(dir=str(local.parent)) as tmp:
            src = local
            if local.name != p.name:
                src = Path(tmp) / p.name
                os.link(local, src)
            code, out, err = self._cmd(["filesystem", "upload", str(src), self._abs(str(p.parent)),
                                        "--conflict-strategy", "skip", "--json"], timeout=6 * 3600)
        self._cache.drop(str(p.parent).strip("/"))
        if code != 0:
            text = (err or out)
            if re.search(r"(not logged|unauthori|401)", text, re.I):
                raise NeedsReauth("Proton-Anmeldung abgelaufen")
            raise ProviderError("Upload fehlgeschlagen: " + text[-400:])

    def download(self, remote_path: str, local: Path) -> None:
        with tempfile.TemporaryDirectory(dir=str(local.parent)) as tmp:
            code, out, err = self._cmd(["filesystem", "download", self._abs(remote_path), tmp], timeout=6 * 3600)
            if code != 0:
                raise ProviderError("Download fehlgeschlagen: " + (err or out)[-300:])
            files = [f for f in Path(tmp).rglob("*") if f.is_file()]
            if len(files) != 1:
                raise ProviderError("Unerwartetes Download-Ergebnis")
            shutil.move(str(files[0]), local)


class ProtonRclone(Destination):
    kind = "proton_rclone"
    display_name = "Proton Drive (rclone)"
    login_fields = (
        {"key": "password", "label": "Proton-Passwort", "secure": True},
        {"key": "totp", "label": "2FA-Code (falls aktiviert)", "secure": False},
        {"key": "mailbox_password", "label": "Mailbox-Passwort (nur bei 2-Passwort-Modus)", "secure": True},
    )

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._cache = _ListingCache()

    @property
    def conf(self) -> Path:
        d = self.sessions_dir / "rclone"
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        return d / "rclone.conf"

    def _env(self) -> dict:
        env = dict(os.environ)
        env["RCLONE_CONFIG"] = str(self.conf)
        return env

    def _cmd(self, args: list[str], timeout: float = 900) -> tuple[int, str, str]:
        argv = [self.config.rclone_bin] + args + ["--retries", "1", "--low-level-retries", "5"]
        assert_safe_rclone(argv)
        return run(argv, timeout=timeout, env=self._env())

    def _obscure(self, secret: str) -> str:
        p = subprocess.run([self.config.rclone_bin, "obscure", "-"], input=secret, capture_output=True,
                           text=True, timeout=30)
        if p.returncode != 0:
            raise ProviderError("rclone obscure fehlgeschlagen")
        return p.stdout.strip()

    def login(self, fields: dict) -> LoginResult:
        pw = fields.get("password") or ""
        if not pw:
            return LoginResult("error", "Passwort erforderlich")
        REDACTOR.add(pw)
        lines = ["[proton]", "type = protondrive", f"username = {self.account['username']}",
                 f"password = {self._obscure(pw)}"]
        if fields.get("mailbox_password"):
            REDACTOR.add(fields["mailbox_password"])
            lines.append(f"mailbox_password = {self._obscure(fields['mailbox_password'])}")
        if fields.get("totp"):
            lines.append(f"2fa = {fields['totp'].strip()}")
        fd = os.open(self.conf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines) + "\n")
        return self.check()

    def check(self) -> LoginResult:
        code, out, err = self._cmd(["about", "proton:", "--json"], timeout=180)
        if code == 0:
            return LoginResult("connected", "Mit Proton Drive verbunden (rclone)")
        msg = (err or out)[-400:]
        if re.search(r"2fa|two.factor", msg, re.I):
            return LoginResult("needs_mfa", "Bitte aktuellen 2FA-Code eingeben und erneut anmelden.")
        return LoginResult("error", msg)

    def usage(self) -> dict | None:
        code, out, _ = self._cmd(["about", "proton:", "--json"], timeout=180)
        if code != 0:
            return None
        try:
            d = json.loads(out)
            return {"total": d.get("total"), "used": d.get("used"), "free": d.get("free")}
        except json.JSONDecodeError:
            return None

    def _listing(self, remote_dir: str) -> dict[str, dict] | None:
        key = remote_dir.strip("/")
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        code, out, err = self._cmd(["lsjson", f"proton:{key}"], timeout=600)
        if code != 0:
            if re.search(r"(not found|directory not found)", err, re.I):
                return None
            raise ProviderError("Auflistung fehlgeschlagen: " + err[-300:])
        result = {e["Name"]: {"name": e["Name"], "size": None if e.get("IsDir") else e.get("Size"),
                              "is_dir": bool(e.get("IsDir"))} for e in json.loads(out or "[]")}
        self._cache.put(key, result)
        return result

    def browse(self, path: str) -> list[dict]:
        self._cache.drop(path.strip("/"))
        return sorted((self._listing(path) or {}).values(), key=lambda e: (not e["is_dir"], e["name"].lower()))

    def stat_size(self, remote_path: str) -> int | None:
        p = PurePosixPath("/" + remote_path.strip("/"))
        e = (self._listing(str(p.parent)) or {}).get(p.name)
        return None if not e or e["is_dir"] else e["size"]

    def invalidate(self, remote_dir: str) -> None:
        self._cache.drop(remote_dir.strip("/"))

    def upload(self, local: Path, remote_path: str) -> None:
        code, out, err = self._cmd(["copyto", str(local), "proton:" + remote_path.strip("/"), "--immutable",
                                    "--protondrive-replace-existing-draft=true"], timeout=6 * 3600)
        self._cache.drop(str(PurePosixPath("/" + remote_path.strip("/")).parent).strip("/"))
        if code != 0:
            raise ProviderError("Upload fehlgeschlagen: " + err[-400:])

    def download(self, remote_path: str, local: Path) -> None:
        code, _, err = self._cmd(["copyto", "proton:" + remote_path.strip("/"), str(local)], timeout=6 * 3600)
        if code != 0:
            raise ProviderError("Download fehlgeschlagen: " + err[-300:])
