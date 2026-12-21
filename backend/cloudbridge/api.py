"""JSON API (standard library only). TLS is terminated by Caddy in front of it;
the API itself listens on the Docker-internal network."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from . import db as D
from .config import Config
from .engine import JobManager
from .providers import REGISTRY, describe, provider_for
from .providers.base import NeedsReauth, ProviderError, Source
from .security import FailureLimiter, token_matches

MAX_BODY = 64 * 1024
STARTED = time.time()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class App:
    def __init__(self, config: Config, database: D.Database, token_hash: str):
        self.config = config
        self.db = database
        self.token_hash = token_hash
        self.limiter = FailureLimiter()
        self.jobs = JobManager(database, config, self.provider)
        self.routes = [
            ("GET", r"/api/v1/status", self.status),
            ("GET", r"/api/v1/providers", lambda req: describe()),
            ("GET", r"/api/v1/accounts", self.list_accounts),
            ("POST", r"/api/v1/accounts", self.add_account),
            ("POST", r"/api/v1/accounts/(?P<id>\w+)/login", self.login),
            ("POST", r"/api/v1/accounts/(?P<id>\w+)/code", self.code),
            ("POST", r"/api/v1/accounts/(?P<id>\w+)/check", self.check),
            ("DELETE", r"/api/v1/accounts/(?P<id>\w+)", self.remove_account),
            ("GET", r"/api/v1/accounts/(?P<id>\w+)/albums", self.albums),
            ("GET", r"/api/v1/accounts/(?P<id>\w+)/browse", self.browse),
            ("GET", r"/api/v1/accounts/(?P<id>\w+)/usage", self.usage),
            ("GET", r"/api/v1/jobs", self.list_jobs),
            ("POST", r"/api/v1/jobs", self.create_job),
            ("GET", r"/api/v1/jobs/(?P<id>\w+)", self.get_job),
            ("POST", r"/api/v1/jobs/(?P<id>\w+)/(?P<action>start|pause|resume|cancel|retry)", self.job_action),
            ("GET", r"/api/v1/jobs/(?P<id>\w+)/files", self.job_files),
            ("GET", r"/api/v1/jobs/(?P<id>\w+)/events", self.job_events),
            ("GET", r"/api/v1/jobs/(?P<id>\w+)/report", self.job_report),
            ("GET", r"/api/v1/settings", lambda req: self.db.settings()),
            ("PUT", r"/api/v1/settings", self.put_settings),
            ("POST", r"/api/v1/sessions/purge", self.purge),
        ]

    # -- helpers ----------------------------------------------------------------
    def provider(self, acc_id: str):
        acc = self.db.account(acc_id)
        if not acc:
            raise ApiError(404, "Konto nicht gefunden")
        return provider_for(acc, self.config.sessions_dir, self.config)

    def _account_out(self, a: dict) -> dict:
        cls = REGISTRY.get(a["provider"])
        return {**a, "provider_name": cls.display_name if cls else a["provider"],
                "roles": list(cls.roles) if cls else []}

    def _login_result(self, acc_id: str, res) -> dict:
        state = res.state if res.state != "connected" else "connected"
        self.db.set_account_state(acc_id, state, res.message)
        return res.to_dict()

    # -- handlers -----------------------------------------------------------
    def status(self, req) -> dict:
        du = shutil.disk_usage(self.config.data_dir)
        mem = {}
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    k, v = line.split(":", 1)
                    if k in ("MemTotal", "MemAvailable"):
                        mem[k] = int(v.strip().split()[0]) * 1024
        except OSError:
            pass
        active = self.jobs.active()
        return {
            "version": __version__,
            "uptime_seconds": time.time() - STARTED,
            "disk": {"total": du.total, "used": du.used, "free": du.free},
            "memory": {"total": mem.get("MemTotal"), "available": mem.get("MemAvailable")},
            "load": os.getloadavg() if hasattr(os, "getloadavg") else None,
            "cpus": os.cpu_count(),
            "active_job": active.job_id if active else None,
            "tools": {
                "icloudpd": bool(shutil.which(self.config.icloudpd_bin)),
                "proton_cli": bool(shutil.which(self.config.proton_cli_bin)),
                "rclone": bool(shutil.which(self.config.rclone_bin)),
            },
        }

    def list_accounts(self, req) -> list:
        return [self._account_out(a) for a in self.db.accounts()]

    def add_account(self, req) -> dict:
        b = req.body
        provider = b.get("provider")
        if provider not in REGISTRY:
            raise ApiError(400, "Unbekannter Anbieter")
        if provider == "local" and not os.environ.get("CB_ALLOW_LOCAL"):
            raise ApiError(403, "Server-Ordner sind deaktiviert")
        username = str(b.get("username") or "").strip()
        if not username:
            raise ApiError(400, "Benutzername fehlt")
        label = str(b.get("label") or REGISTRY[provider].display_name)[:80]
        return self._account_out(self.db.add_account(provider, label, username))

    def login(self, req) -> dict:
        p = self.provider(req.params["id"])
        return self._login_result(p.account["id"], p.login(req.body))

    def code(self, req) -> dict:
        p = self.provider(req.params["id"])
        return self._login_result(p.account["id"], p.submit_code(str(req.body.get("code", ""))))

    def check(self, req) -> dict:
        p = self.provider(req.params["id"])
        return self._login_result(p.account["id"], p.check())

    def remove_account(self, req) -> dict:
        p = self.provider(req.params["id"])
        active = self.jobs.active()
        if active and p.account["id"] in (active.job["source_account"], active.job["dest_account"]):
            raise ApiError(409, "Konto wird von einer laufenden Übertragung verwendet")
        p.disconnect()
        self.db.delete_account(p.account["id"])
        return {"removed": True}

    def albums(self, req) -> list:
        p = self.provider(req.params["id"])
        if not isinstance(p, Source):
            raise ApiError(400, "Kein Quellkonto")
        return p.albums()

    def browse(self, req) -> list:
        return self.provider(req.params["id"]).browse(req.query.get("path", ["/"])[0])

    def usage(self, req) -> dict:
        return self.provider(req.params["id"]).usage() or {}

    def list_jobs(self, req) -> list:
        return [self.jobs.snapshot(j["id"]) for j in self.db.jobs()[:100]]

    def create_job(self, req) -> dict:
        b = req.body
        src, dst = self.db.account(b.get("source", "")), self.db.account(b.get("destination", ""))
        if not src or not dst:
            raise ApiError(400, "Quelle oder Ziel fehlt")
        if "source" not in REGISTRY[src["provider"]].roles or "destination" not in REGISTRY[dst["provider"]].roles:
            raise ApiError(400, "Quelle/Ziel-Kombination nicht möglich")
        folder = str(b.get("dest_folder") or "CloudBridge").strip()
        if ".." in folder.split("/"):
            raise ApiError(400, "Ungültiger Zielordner")
        selection = b.get("selection") or {"mode": "library"}
        org = b.get("organization", "year_month")
        if org not in ("original", "year", "year_month", "albums", "flat"):
            raise ApiError(400, "Unbekannte Organisation")
        if org == "albums" and selection.get("mode") != "albums":
            raise ApiError(400, "'Nach Alben' setzt eine Album-Auswahl voraus")
        policy = b.get("duplicate_policy") or self.db.settings()["duplicate_policy"]
        if policy not in ("skip", "rename"):
            raise ApiError(400, "Überschreiben wird aus Sicherheitsgründen nicht unterstützt")
        job = self.db.create_job(src["id"], dst["id"], folder, selection, org, policy)
        if b.get("start", True):
            self.jobs.start(job["id"])
        return self.jobs.snapshot(job["id"])

    def get_job(self, req) -> dict:
        return self.jobs.snapshot(req.params["id"])

    def job_action(self, req) -> dict:
        jid, action = req.params["id"], req.params["action"]
        if action == "retry":
            n = self.jobs.retry_failed(jid)
            self.db.log(jid, "info", f"{n} Dateien werden erneut versucht")
        else:
            getattr(self.jobs, action)(jid)
        time.sleep(0.2)
        return self.jobs.snapshot(jid)

    def job_files(self, req) -> list:
        state = req.query.get("state", [None])[0]
        limit = min(int(req.query.get("limit", ["200"])[0]), 1000)
        offset = int(req.query.get("offset", ["0"])[0])
        return self.db.files(req.params["id"], state, limit, offset)

    def job_events(self, req) -> list:
        return self.db.events(req.params["id"])

    def job_report(self, req) -> dict:
        return self.jobs.report(req.params["id"])

    def put_settings(self, req) -> dict:
        b = req.body
        if "parallel_uploads" in b and not 1 <= int(b["parallel_uploads"]) <= 8:
            raise ApiError(400, "Parallele Übertragungen: 1–8")
        if "staging_limit_gb" in b and not 1 <= float(b["staging_limit_gb"]) <= 500:
            raise ApiError(400, "Zwischenspeicher: 1–500 GB")
        if b.get("duplicate_policy") not in (None, "skip", "rename"):
            raise ApiError(400, "Überschreiben wird nicht unterstützt")
        try:
            return self.db.update_settings(b)
        except KeyError as e:
            raise ApiError(400, f"Unbekannte Einstellung {e}") from e

    def purge(self, req) -> dict:
        if self.jobs.active():
            raise ApiError(409, "Bitte zuerst die laufende Übertragung abbrechen")
        n = 0
        for acc in self.db.accounts():
            provider_for(acc, self.config.sessions_dir, self.config).disconnect()
            self.db.delete_account(acc["id"])
            n += 1
        shutil.rmtree(self.config.sessions_dir, ignore_errors=True)
        self.config.sessions_dir.mkdir(parents=True, exist_ok=True)
        return {"removed_accounts": n}

    # -- dispatch ---------------------------------------------------------------
    def dispatch(self, method: str, path: str, req) -> tuple[int, object]:
        for m, pattern, fn in self.routes:
            if m != method:
                continue
            match = re.fullmatch(pattern, path)
            if match:
                req.params = match.groupdict()
                return 200, fn(req)
        raise ApiError(404, "Nicht gefunden")


class _Req:
    def __init__(self, body: dict, query: dict):
        self.body = body
        self.query = query
        self.params: dict = {}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CloudBridge"
        sys_version = ""

        def log_message(self, fmt, *args):  # no request logging: paths can carry account ids only
            pass

        def _client_ip(self) -> str:
            if app.config.trust_proxy:
                fwd = self.headers.get("X-Forwarded-For")
                if fwd:
                    return fwd.split(",")[0].strip()
            return self.client_address[0]

        def _send(self, status: int, payload: object) -> None:
            data = json.dumps(payload, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _handle(self, method: str) -> None:
            url = urlparse(self.path)
            if method == "GET" and url.path == "/api/v1/health":
                return self._send(200, {"ok": True, "version": __version__})
            ip = self._client_ip()
            if app.limiter.blocked(ip):
                return self._send(429, {"error": "Zu viele Fehlversuche, bitte später erneut versuchen"})
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or not token_matches(auth[7:].strip(), app.token_hash):
                app.limiter.fail(ip)
                return self._send(401, {"error": "Nicht autorisiert"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._send(413, {"error": "Anfrage zu groß"})
            body = {}
            if length:
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, {"error": "Ungültiges JSON"})
                if not isinstance(body, dict):
                    return self._send(400, {"error": "JSON-Objekt erwartet"})
            try:
                status, payload = app.dispatch(method, url.path, _Req(body, parse_qs(url.query)))
                self._send(status, payload)
            except ApiError as e:
                self._send(e.status, {"error": e.message})
            except NeedsReauth as e:
                self._send(409, {"error": str(e), "code": "needs_reauth"})
            except (ProviderError, KeyError, ValueError) as e:
                self._send(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001
                app.db.log(None, "error", f"API: {type(e).__name__}: {e}")
                self._send(500, {"error": "Interner Fehler"})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PUT(self):
            self._handle("PUT")

        def do_DELETE(self):
            self._handle("DELETE")

    return Handler


def serve(app: App, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.daemon_threads = True
    return server
