"""Transfer engine.

Flow per job:
  1. Inventory: ask the source which files it will produce (exact relative paths).
  2. Fetch phases: the source downloads into staging/<job>. Workers pick up every
     complete file, hash it, upload it, verify it, then replace the local copy with
     a sparse placeholder of the same size (no disk blocks). Placeholders let the
     source tool recognise the file as done on any rerun.
  3. Backpressure: when real bytes in staging exceed the limit, the download
     process is paused (SIGSTOP) until uploads drain the folder.
  4. A second pass picks up anything the inventory listed but that never arrived.

Never deletes or overwrites anything at the destination; never touches the source.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from . import db as D
from .providers.base import Destination, FetchPhase, NeedsReauth, ProviderError, Source


class Cancelled(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_placeholder(path: Path) -> None:
    """Free the file's disk blocks but keep name, size and mtime."""
    st = path.stat()
    with open(path, "r+b") as f:
        f.truncate(0)
        f.truncate(st.st_size)
    os.utime(path, (st.st_atime, st.st_mtime))


def real_bytes(st: os.stat_result) -> int:
    return getattr(st, "st_blocks", 0) * 512 if hasattr(st, "st_blocks") else st.st_size


def remote_join(folder: str, rel: str) -> str:
    return str(PurePosixPath("/" + folder.strip("/")) / rel)


class JobRunner:
    SCAN_INTERVAL = 1.0

    def __init__(self, database: D.Database, config, job_id: str, source: Source, dest: Destination,
                 on_finish=None):
        self.db = database
        self.config = config
        self.job_id = job_id
        self.source = source
        self.dest = dest
        self.on_finish = on_finish
        job = database.job(job_id)
        self.job = job
        self.settings = database.settings()
        self.staging = config.staging_dir / job_id
        self.staging.mkdir(parents=True, exist_ok=True)
        self._pause = threading.Event()
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self.current: dict[str, float] = {}
        self.final_rels: set[str] = {
            r["rel_path"] for r in database.query(
                "SELECT rel_path FROM files WHERE job_id=? AND state IN (?,?,?,?,?)", (job_id, *D.FINAL))
        }
        self._samples: deque = deque()  # (monotonic time, bytes) for current speed
        self.bytes_this_run = 0
        self.run_started = time.monotonic()
        self.phase = ""
        self.fetch_state = "idle"  # idle | downloading | throttled | paused | finished
        self.staging_bytes = 0
        self.reauth: str | None = None
        self._uploaded = 0
        self._sha_claims: dict[str, threading.Event] = {}
        self._thread = threading.Thread(target=self._run, name=f"job-{job_id}", daemon=True)

    # -- control ----------------------------------------------------------------
    def start(self) -> None:
        self._thread.start()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    def cancel(self) -> None:
        self._cancel.set()
        self._pause.clear()

    def alive(self) -> bool:
        return self._thread.is_alive()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def log(self, level: str, msg: str) -> None:
        self.db.log(self.job_id, level, msg)

    # -- main loop --------------------------------------------------------------
    def _run(self) -> None:
        t0 = time.monotonic()
        final_state, error = "completed", None
        try:
            self.db.update_job(self.job_id, state="running", error=None,
                               started=self.job["started"] or time.time())
            phases = self.source.phases(self.job["selection"], self.job["organization"])
            if not self.job["inventory_done"]:
                self.db.update_job(self.job_id, state="analyzing")
                self.log("info", "Quelldaten werden analysiert …")
                for ph in phases:
                    self._check_cancel()
                    self.phase = f"Analyse: {ph.name}"
                    paths = self.source.inventory(ph, self.staging)
                    added = self.db.add_expected(self.job_id, paths)
                    self.log("info", f"{ph.name}: {len(paths)} Dateien gefunden ({added} neu)")
                self.db.update_job(self.job_id, inventory_done=1, state="running")
            for attempt in (1, 2):
                for ph in phases:
                    self._run_phase(ph)
                missing = self._missing()
                if missing == 0:
                    break
                if attempt == 1:
                    self.log("warning", f"{missing} erwartete Dateien fehlen noch, zweiter Durchlauf")
            missing = self._missing()
            c = self.db.counts(self.job_id)
            failed = c["by_state"].get(D.FAILED, 0) + c["by_state"].get(D.SKIPPED_CONFLICT, 0)
            if missing or failed:
                final_state = "completed_with_errors"
                error = f"{missing} nicht geliefert, {failed} fehlgeschlagen/Konflikt"
                for r in self.db.query("SELECT rel_path FROM files WHERE job_id=? AND state=?",
                                       (self.job_id, D.PENDING)):
                    self.db.upsert_file(self.job_id, r["rel_path"], state=D.FAILED,
                                        error="Von der Quelle nicht geliefert")
            self.log("info", "Übertragung abgeschlossen" + (f" mit Fehlern: {error}" if error else ""))
        except Cancelled:
            final_state, error = "cancelled", None
            self.log("info", "Übertragung abgebrochen")
        except NeedsReauth as e:
            final_state, error = "needs_reauth", str(e)
            self.log("error", str(e))
        except Exception as e:  # noqa: BLE001
            final_state, error = "failed", f"{type(e).__name__}: {e}"
            self.log("error", error)
        finally:
            self.fetch_state = "finished"
            self.db.add_active_seconds(self.job_id, time.monotonic() - t0)
            fields = {"state": final_state, "error": error}
            if final_state in ("completed", "completed_with_errors", "cancelled"):
                fields["finished"] = time.time()
            self.db.update_job(self.job_id, **fields)
            if final_state == "completed":
                shutil.rmtree(self.staging, ignore_errors=True)
            if self.on_finish:
                self.on_finish(self.job_id, final_state)

    def _missing(self) -> int:
        r = self.db.one("SELECT COUNT(*) n FROM files WHERE job_id=? AND state=?", (self.job_id, D.PENDING))
        return r["n"] if r else 0

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise Cancelled()
        if self.reauth:
            raise NeedsReauth(self.reauth)

    # -- one fetch phase ---------------------------------------------------------
    def _run_phase(self, ph: FetchPhase) -> None:
        self._check_cancel()
        self.phase = ph.name
        self.log("info", f"Starte: {ph.name}")
        fetch_started = time.time()
        handle = self.source.start_fetch(ph, self.staging, log=self._fetch_log)
        self.fetch_state = "downloading"
        workers = max(1, int(self.settings.get("parallel_uploads", self.config.parallel_uploads)))
        limit = int(float(self.settings.get("staging_limit_gb", 20)) * 1024**3) \
            if "staging_limit_gb" in self.settings else self.config.staging_limit_bytes
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="upload")
        inflight: dict[str, Future] = {}
        seen: dict[str, tuple[int, float]] = {}
        user_paused = False
        try:
            while True:
                if self._cancel.is_set():
                    handle.stop()
                    raise Cancelled()
                if self._pause.is_set():
                    if not user_paused:
                        handle.pause()
                        user_paused = True
                        self.fetch_state = "paused"
                        self.db.update_job(self.job_id, state="paused")
                        self.log("info", "Pausiert")
                    time.sleep(0.5)
                    continue
                if user_paused:
                    user_paused = False
                    handle.resume()
                    self.db.update_job(self.job_id, state="running")
                    self.log("info", "Fortgesetzt")
                if self.reauth:
                    handle.stop()
                    raise NeedsReauth(self.reauth)

                for rel in [r for r, f in inflight.items() if f.done()]:
                    inflight.pop(rel)

                running = handle.running()
                ready, staged = self._scan(seen, running, handle.is_paused(), fetch_started, inflight)
                self.staging_bytes = staged
                for rel in ready:
                    if len(inflight) >= workers * 2:
                        break
                    inflight[rel] = pool.submit(self._process, rel)

                if running:
                    if staged > limit and not handle.is_paused():
                        handle.pause()
                        self.fetch_state = "throttled"
                        self.log("info", "Zwischenspeicher voll – Download wartet auf Uploads")
                    elif staged < limit * 0.7 and handle.is_paused():
                        handle.resume()
                        self.fetch_state = "downloading"
                elif not inflight and not ready:
                    break
                time.sleep(self.SCAN_INTERVAL)
            err = handle.error()  # may raise NeedsReauth
            if err:
                self.log("warning", f"{ph.name}: {err}")
        finally:
            for f in list(inflight.values()):
                try:
                    f.result()
                except Exception:  # noqa: BLE001
                    pass
            pool.shutdown(wait=True)
            if handle.running():
                handle.stop()
            self.fetch_state = "idle"

    def _scan(self, seen, fetch_running, fetch_paused, fetch_started, inflight) -> tuple[list[str], int]:
        """Find files that are completely downloaded and not yet handled."""
        ready: list[str] = []
        staged = 0
        root = self.staging
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if name.startswith(".") or name.endswith(".part") or name.endswith(".cbtmp"):
                    continue
                full = Path(dirpath) / name
                rel = full.relative_to(root).as_posix()
                if rel in self.final_rels:
                    continue
                try:
                    st = full.stat()
                except FileNotFoundError:
                    continue
                staged += real_bytes(st)
                if rel in inflight:
                    continue
                prev = seen.get(rel)
                now = time.monotonic()
                if not prev or prev[0] != st.st_size:
                    seen[rel] = (st.st_size, now)
                    prev = seen[rel]
                complete = (
                    not fetch_running
                    # icloudpd stamps the creation date as mtime once a download is complete
                    or st.st_mtime < fetch_started - 120
                    or (not fetch_paused and now - prev[1] >= 5)
                )
                if complete:
                    ready.append(rel)
        return ready, staged

    def _fetch_log(self, line: str) -> None:
        low = line.lower()
        if "error" in low or "warning" in low or "failed" in low:
            self.log("warning", line[:500])

    # -- one file --------------------------------------------------------------
    def _retry(self, fn, *args, what: str):
        delay = float(getattr(self.config, "retry_base_delay", 5.0))
        last: Exception | None = None
        for attempt in range(1, self.config.max_retries + 1):
            if self._cancel.is_set():
                raise Cancelled()
            try:
                return fn(*args)
            except NeedsReauth:
                raise
            except Exception as e:  # noqa: BLE001
                last = e
                if attempt < self.config.max_retries:
                    self.log("warning", f"{what} fehlgeschlagen (Versuch {attempt}): {e}")
                    time.sleep(min(delay, 300))
                    delay *= 3
        raise ProviderError(f"{what}: {last}")

    def _process(self, rel: str) -> None:
        path = self.staging / rel
        with self._lock:
            self.current[rel] = time.time()
        try:
            self._process_inner(rel, path)
        except NeedsReauth as e:
            self.reauth = str(e)
            self.db.upsert_file(self.job_id, rel, state=D.PENDING)
        except Cancelled:
            self.db.upsert_file(self.job_id, rel, state=D.PENDING)
        except Exception as e:  # noqa: BLE001
            self.db.upsert_file(self.job_id, rel, state=D.FAILED, error=str(e)[:500])
            self.log("error", f"{rel}: {e}")
            self._finalize_local(rel, path)
        finally:
            with self._lock:
                self.current.pop(rel, None)

    def _finalize_local(self, rel: str, path: Path) -> None:
        try:
            make_placeholder(path)
        except OSError:
            pass
        self.final_rels.add(rel)

    def _process_inner(self, rel: str, path: Path) -> None:
        row = self.db.file(self.job_id, rel)
        attempts = (row["attempts"] if row else 0) + 1
        self.db.upsert_file(self.job_id, rel, state=D.UPLOADING, attempts=attempts)
        size = path.stat().st_size
        sha = sha256_file(path)
        remote = remote_join(self.job["dest_folder"], rel)

        claim = None
        if self.settings.get("skip_identical_content", True):
            # Only one worker at a time may handle a given content hash.
            while True:
                with self._lock:
                    other = self._sha_claims.get(sha)
                    if other is None:
                        claim = threading.Event()
                        self._sha_claims[sha] = claim
                        break
                other.wait()
            try:
                prev = self.db.sha_done(self.job_id, sha)
                if prev and prev["rel_path"] != rel:
                    self.db.upsert_file(self.job_id, rel, state=D.DUPLICATE, size=size, sha256=sha,
                                        remote_path=prev["remote_path"], verified="sha256-match",
                                        error=f"Inhaltsgleich mit {prev['rel_path']}")
                    self._finalize_local(rel, path)
                    return
                self._upload_verified(rel, path, size, sha, remote)
            finally:
                with self._lock:
                    self._sha_claims.pop(sha, None)
                claim.set()
            return
        self._upload_verified(rel, path, size, sha, remote)

    def _upload_verified(self, rel: str, path: Path, size: int, sha: str, remote: str) -> None:

        existing = self._retry(self.dest.stat_size, remote, what="Zielprüfung")
        if existing is not None:
            if existing == size:
                self.db.upsert_file(self.job_id, rel, state=D.SKIPPED_EXISTING, size=size, sha256=sha,
                                    remote_path=remote, verified="size")
                self._finalize_local(rel, path)
                return
            if self.job["duplicate_policy"] == "rename":
                remote = self._free_name(remote)
            else:
                self.db.upsert_file(self.job_id, rel, state=D.SKIPPED_CONFLICT, size=size, sha256=sha,
                                    remote_path=remote,
                                    error=f"Am Ziel liegt eine andere Datei gleichen Namens ({existing} B). Nicht überschrieben.")
                self._finalize_local(rel, path)
                return

        self._retry(self.dest.upload, path, remote, what="Upload")
        self.dest.invalidate(str(PurePosixPath(remote).parent))
        got = self._retry(self.dest.stat_size, remote, what="Verifikation")
        if got != size:
            raise ProviderError(f"Verifikation fehlgeschlagen: Ziel hat {got} statt {size} Bytes")
        verified = "size"
        with self._lock:
            self._uploaded += 1
            n = self._uploaded
        every = int(self.settings.get("verify_sample_every", self.config.verify_sample_every) or 0)
        if every and (n == 1 or n % every == 0):
            with tempfile.TemporaryDirectory(dir=str(self.staging)) as tmp:
                back = Path(tmp) / "verify.bin"
                self._retry(self.dest.download, remote, back, what="Stichproben-Download")
                if sha256_file(back) != sha:
                    raise ProviderError("SHA-256 der hochgeladenen Datei stimmt nicht überein")
            verified = "sha256"
        self.db.upsert_file(self.job_id, rel, state=D.DONE, size=size, sha256=sha, remote_path=remote,
                            verified=verified, error=None)
        with self._lock:
            self._samples.append((time.monotonic(), size))
            self.bytes_this_run += size
        self._finalize_local(rel, path)

    def _free_name(self, remote: str) -> str:
        p = PurePosixPath(remote)
        for i in range(1, 1000):
            cand = str(p.with_name(f"{p.stem} ({i}){p.suffix}"))
            if self._retry(self.dest.stat_size, cand, what="Zielprüfung") is None:
                return cand
        raise ProviderError("Kein freier Dateiname gefunden")

    # -- live numbers -----------------------------------------------------------
    def live(self) -> dict:
        now = time.monotonic()
        with self._lock:
            while self._samples and now - self._samples[0][0] > 30:
                self._samples.popleft()
            window = sum(b for _, b in self._samples)
            span = min(30.0, max(1.0, now - self.run_started))
            current = [{"path": k, "since": v} for k, v in sorted(self.current.items(), key=lambda x: x[1])]
            avg = self.bytes_this_run / max(1.0, now - self.run_started)
        return {
            "phase": self.phase,
            "fetch_state": self.fetch_state,
            "staging_bytes": self.staging_bytes,
            "speed_bps": window / span,
            "avg_speed_bps": avg,
            "current_files": current,
            "needs_reauth": self.reauth,
        }


class JobManager:
    """Owns the runners. One active job at a time keeps API limits and disk predictable."""

    def __init__(self, database: D.Database, config, provider_factory):
        self.db = database
        self.config = config
        self.provider_factory = provider_factory
        self.runners: dict[str, JobRunner] = {}
        self._lock = threading.Lock()
        for j in database.query("SELECT id FROM jobs WHERE state IN ('running','analyzing','paused')"):
            database.update_job(j["id"], state="interrupted", error="Server wurde neu gestartet")

    def active(self) -> JobRunner | None:
        with self._lock:
            for r in self.runners.values():
                if r.alive():
                    return r
        return None

    def start(self, job_id: str) -> None:
        job = self.db.job(job_id)
        if not job:
            raise KeyError(job_id)
        if job["state"] in ("completed",):
            raise ProviderError("Übertragung ist bereits abgeschlossen")
        if self.active():
            raise ProviderError("Es läuft bereits eine Übertragung")
        src = self.provider_factory(job["source_account"])
        dst = self.provider_factory(job["dest_account"])
        if not isinstance(src, Source) or not isinstance(dst, Destination):
            raise ProviderError("Quelle oder Ziel ungeeignet")
        runner = JobRunner(self.db, self.config, job_id, src, dst)
        with self._lock:
            self.runners[job_id] = runner
        runner.start()

    def pause(self, job_id: str) -> None:
        r = self.runners.get(job_id)
        if not r or not r.alive():
            raise ProviderError("Übertragung läuft nicht")
        r.pause()

    def resume(self, job_id: str) -> None:
        r = self.runners.get(job_id)
        if r and r.alive():
            r.resume()
            return
        self.start(job_id)

    def cancel(self, job_id: str) -> None:
        r = self.runners.get(job_id)
        if r and r.alive():
            r.cancel()
        else:
            self.db.update_job(job_id, state="cancelled", finished=time.time())

    def retry_failed(self, job_id: str) -> int:
        """Remove placeholders of failed files so the source fetches them again."""
        if self.active():
            raise ProviderError("Es läuft bereits eine Übertragung")
        staging = self.config.staging_dir / job_id
        rows = self.db.query("SELECT rel_path FROM files WHERE job_id=? AND state IN (?,?)",
                             (job_id, D.FAILED, D.PENDING))
        for r in rows:
            (staging / r["rel_path"]).unlink(missing_ok=True)
            self.db.upsert_file(job_id, r["rel_path"], state=D.PENDING, error=None, attempts=0)
        self.db.update_job(job_id, state="interrupted", finished=None)
        self.start(job_id)
        return len(rows)

    def snapshot(self, job_id: str) -> dict:
        job = self.db.job(job_id)
        if not job:
            raise KeyError(job_id)
        c = self.db.counts(job_id)
        bs = c["by_state"]
        ok = sum(bs.get(s, 0) for s in D.FINAL_OK)
        failed = bs.get(D.FAILED, 0)
        conflicts = bs.get(D.SKIPPED_CONFLICT, 0)
        total = c["total"]
        finished = ok + failed + conflicts
        sized = self.db.one("SELECT COUNT(*) n, COALESCE(SUM(size),0) b FROM files WHERE job_id=? AND size IS NOT NULL",
                            (job_id,))
        avg_file = (sized["b"] / sized["n"]) if sized and sized["n"] else None
        remaining = max(0, total - finished)
        est_total = c["bytes_done"] + (remaining * avg_file if avg_file else 0)
        r = self.runners.get(job_id)
        live = r.live() if r and r.alive() else None
        speed = live["speed_bps"] if live else 0
        avg_speed = (c["bytes_done"] / job["active_seconds"]) if job["active_seconds"] else 0
        if live and live["avg_speed_bps"]:
            avg_speed = live["avg_speed_bps"]
        eta = (remaining * avg_file / speed) if (speed and avg_file) else None
        return {
            "job": job,
            "total_files": total,
            "finished_files": finished,
            "percent": (finished / total * 100) if total else 0.0,
            "bytes_done": c["bytes_done"],
            "bytes_total_estimate": est_total,
            "photos_done": c["by_kind_done"].get("photo", 0),
            "videos_done": c["by_kind_done"].get("video", 0),
            "live_videos_done": c["by_kind_done"].get("live", 0),
            "other_done": c["by_kind_done"].get("other", 0),
            "uploaded": bs.get(D.DONE, 0),
            "skipped_existing": bs.get(D.SKIPPED_EXISTING, 0),
            "duplicates": bs.get(D.DUPLICATE, 0),
            "conflicts": conflicts,
            "failed": failed,
            "pending": bs.get(D.PENDING, 0) + bs.get(D.UPLOADING, 0),
            "speed_bps": speed,
            "avg_speed_bps": avg_speed,
            "eta_seconds": eta,
            "live": live,
        }

    def report(self, job_id: str) -> dict:
        s = self.snapshot(job_id)
        job = s["job"]
        verified = {r["verified"] or "none": r["n"] for r in self.db.query(
            "SELECT verified, COUNT(*) n FROM files WHERE job_id=? AND state IN (?,?,?) GROUP BY verified",
            (job_id, *D.FINAL_OK))}
        problems = self.db.query(
            "SELECT rel_path, state, error FROM files WHERE job_id=? AND state IN (?,?,?) ORDER BY rel_path LIMIT 1000",
            (job_id, D.FAILED, D.SKIPPED_CONFLICT, D.PENDING))
        dur = (job["finished"] or time.time()) - job["started"] if job["started"] else 0
        return {
            "job_id": job_id,
            "state": job["state"],
            "source_files_found": s["total_files"],
            "transferred": s["uploaded"],
            "already_present": s["skipped_existing"],
            "duplicates_skipped": s["duplicates"],
            "conflicts_not_overwritten": s["conflicts"],
            "failed": s["failed"],
            "not_delivered": s["pending"],
            "bytes_transferred": s["bytes_done"],
            "photos": s["photos_done"],
            "videos": s["videos_done"],
            "live_photo_videos": s["live_videos_done"],
            "wall_seconds": dur,
            "active_seconds": job["active_seconds"],
            "verification": verified,
            "problems": problems,
        }
