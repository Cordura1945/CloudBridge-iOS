"""End-to-end tests of the transfer engine with synthetic files (no network)."""
from __future__ import annotations

import hashlib
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloudbridge import db as D  # noqa: E402
from cloudbridge.config import Config  # noqa: E402
from cloudbridge.engine import JobManager, make_placeholder, real_bytes  # noqa: E402
from cloudbridge.providers import provider_for  # noqa: E402
from cloudbridge.providers.base import ProviderError  # noqa: E402
from cloudbridge.providers.local import LocalFolder  # noqa: E402


def write(path: Path, data: bytes, mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if mtime:
        os.utime(path, (mtime, mtime))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Env:
    def __init__(self, tmp: Path, fetch_delay: float = 0.0, staging_gb: float = 20):
        self.tmp = tmp
        self.src = tmp / "icloud"
        self.dst = tmp / "proton"
        self.src.mkdir()
        self.dst.mkdir()
        self.config = Config(data_dir=tmp / "data", staging_dir=tmp / "data" / "staging",
                             max_retries=3, retry_base_delay=0.01, verify_sample_every=2,
                             test_fetch_delay=fetch_delay)
        self.config.ensure_dirs()
        self.db = D.Database(self.config.db_path)
        self.db.update_settings({"staging_limit_gb": staging_gb, "parallel_uploads": 3})
        self.src_acc = self.db.add_account("local", "Quelle", str(self.src))
        self.dst_acc = self.db.add_account("local", "Ziel", str(self.dst))
        self.wrappers: dict = {}
        tmp_db = self.db
        import atexit
        atexit.register(tmp_db.close)
        self.manager = JobManager(self.db, self.config, self.factory)

    def factory(self, acc_id: str):
        if acc_id in self.wrappers:
            return self.wrappers[acc_id]
        return provider_for(self.db.account(acc_id), self.config.sessions_dir, self.config)

    def job(self, selection=None, org="year_month", policy="skip", folder="Backup"):
        return self.db.create_job(self.src_acc["id"], self.dst_acc["id"], folder,
                                  selection or {"mode": "library"}, org, policy)

    def run(self, job_id: str, timeout: float = 60) -> dict:
        self.manager.start(job_id)
        self.wait(job_id, timeout)
        return self.manager.snapshot(job_id)

    def wait(self, job_id: str, timeout: float = 60) -> None:
        deadline = time.time() + timeout
        r = self.manager.runners[job_id]
        while r.alive() and time.time() < deadline:
            time.sleep(0.05)
        if r.alive():
            raise AssertionError("job did not finish")


def library(src: Path, n_photos=12, n_videos=3, seed=1) -> dict[str, str]:
    rnd = random.Random(seed)
    files = {}
    base = time.time() - 400 * 86400
    for i in range(n_photos):
        rel = f"2024/0{1 + i % 3}/IMG_{1000 + i}.HEIC"
        write(src / rel, rnd.randbytes(rnd.randint(2000, 60000)), base + i)
        files[rel] = sha(src / rel)
        if i % 4 == 0:  # live photo companion
            mov = rel.replace(".HEIC", "_HEVC.MOV")
            write(src / mov, rnd.randbytes(30000), base + i)
            files[mov] = sha(src / mov)
    for i in range(n_videos):
        rel = f"2023/12/VID_{i}.MP4"
        write(src / rel, rnd.randbytes(300_000 + i), base)
        files[rel] = sha(src / rel)
    return files


class EngineTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_full_transfer_is_complete_and_identical(self):
        env = Env(self.tmp)
        files = library(env.src)
        job = env.job()
        snap = env.run(job["id"])
        self.assertEqual(snap["job"]["state"], "completed", env.db.events(job["id"]))
        self.assertEqual(snap["total_files"], len(files))
        self.assertEqual(snap["uploaded"], len(files))
        self.assertEqual(snap["failed"], 0)
        for rel, digest in files.items():
            self.assertEqual(sha(env.dst / "Backup" / rel), digest, rel)
        self.assertEqual(snap["videos_done"], 3)
        self.assertEqual(snap["live_videos_done"], 3)
        self.assertEqual(snap["photos_done"], 12)
        # source untouched
        for rel, digest in files.items():
            self.assertEqual(sha(env.src / rel), digest)
        # staging removed after success
        self.assertFalse((env.config.staging_dir / job["id"]).exists())
        rep = env.manager.report(job["id"])
        self.assertIn("sha256", rep["verification"])

    def test_existing_identical_skipped_and_conflict_never_overwritten(self):
        env = Env(self.tmp)
        files = library(env.src, n_photos=4, n_videos=1)
        rel_same, rel_conf = sorted(files)[0], sorted(files)[1]
        write(env.dst / "Backup" / rel_same, (env.src / rel_same).read_bytes())
        write(env.dst / "Backup" / rel_conf, b"DIFFERENT USER FILE")
        snap = env.run(env.job()["id"])
        self.assertEqual(snap["skipped_existing"], 1)
        self.assertEqual(snap["conflicts"], 1)
        self.assertEqual((env.dst / "Backup" / rel_conf).read_bytes(), b"DIFFERENT USER FILE")
        self.assertEqual(snap["job"]["state"], "completed_with_errors")

    def test_rename_policy_keeps_both(self):
        env = Env(self.tmp)
        files = library(env.src, n_photos=2, n_videos=0)
        rel = sorted(files)[0]
        write(env.dst / "Backup" / rel, b"OLD")
        snap = env.run(env.job(policy="rename")["id"])
        self.assertEqual(snap["job"]["state"], "completed")
        p = env.dst / "Backup" / rel
        self.assertEqual(p.read_bytes(), b"OLD")
        renamed = p.with_name(f"{p.stem} (1){p.suffix}")
        self.assertEqual(sha(renamed), files[rel])

    def test_identical_content_detected(self):
        env = Env(self.tmp)
        data = os.urandom(5000)
        write(env.src / "2024/01/A.JPG", data)
        write(env.src / "2024/02/A_copy.JPG", data)
        snap = env.run(env.job()["id"])
        self.assertEqual(snap["uploaded"], 1)
        self.assertEqual(snap["duplicates"], 1)

    def test_retry_on_transient_errors(self):
        env = Env(self.tmp)
        files = library(env.src, n_photos=5, n_videos=1)
        real = LocalFolder(env.dst_acc, env.config.sessions_dir, env.config)
        fails = {"n": 0}
        orig = real.upload

        def flaky(local, remote):
            if fails["n"] < 4:
                fails["n"] += 1
                raise ProviderError("HTTP 429 Too Many Requests")
            return orig(local, remote)

        real.upload = flaky
        env.wrappers[env.dst_acc["id"]] = real
        snap = env.run(env.job()["id"])
        self.assertEqual(snap["job"]["state"], "completed")
        self.assertEqual(snap["uploaded"], len(files))

    def test_permanent_failure_reported_and_retry_failed(self):
        env = Env(self.tmp)
        files = library(env.src, n_photos=3, n_videos=0)
        bad = sorted(files)[0]
        real = LocalFolder(env.dst_acc, env.config.sessions_dir, env.config)
        orig = real.upload
        broken = {"on": True}

        def upload(local, remote):
            if broken["on"] and remote.endswith(bad):
                raise ProviderError("permanent")
            return orig(local, remote)

        real.upload = upload
        env.wrappers[env.dst_acc["id"]] = real
        job = env.job()
        snap = env.run(job["id"])
        self.assertEqual(snap["failed"], 1)
        self.assertEqual(snap["job"]["state"], "completed_with_errors")
        broken["on"] = False
        env.manager.retry_failed(job["id"])
        env.wait(job["id"])
        snap = env.manager.snapshot(job["id"])
        self.assertEqual(snap["failed"], 0, env.db.events(job["id"]))
        self.assertEqual(snap["job"]["state"], "completed")
        self.assertEqual(sha(env.dst / "Backup" / bad), files[bad])

    def test_cancel_then_resume_without_double_upload(self):
        env = Env(self.tmp, fetch_delay=0.05)
        files = library(env.src, n_photos=30, n_videos=2)
        real = LocalFolder(env.dst_acc, env.config.sessions_dir, env.config)
        uploads: list[str] = []
        orig = real.upload

        def counting(local, remote):
            uploads.append(remote)
            return orig(local, remote)

        real.upload = counting
        env.wrappers[env.dst_acc["id"]] = real
        job = env.job()
        env.manager.start(job["id"])
        deadline = time.time() + 30
        while len(uploads) < 5 and time.time() < deadline:
            time.sleep(0.02)
        env.manager.cancel(job["id"])
        env.wait(job["id"])
        self.assertEqual(env.db.job(job["id"])["state"], "cancelled")
        # simulate server restart: new manager, resume
        env.manager = JobManager(env.db, env.config, env.factory)
        env.manager.resume(job["id"])
        env.wait(job["id"])
        snap = env.manager.snapshot(job["id"])
        self.assertEqual(snap["job"]["state"], "completed", env.db.events(job["id"]))
        self.assertEqual(len(uploads), len(set(uploads)), "a file was uploaded twice")
        self.assertEqual(len(set(uploads)), len(files))

    def test_pause_and_resume(self):
        env = Env(self.tmp, fetch_delay=0.05)
        files = library(env.src, n_photos=20, n_videos=0)
        job = env.job()
        env.manager.start(job["id"])
        time.sleep(0.3)
        env.manager.pause(job["id"])
        time.sleep(0.8)
        self.assertEqual(env.db.job(job["id"])["state"], "paused")
        n1 = env.manager.snapshot(job["id"])["finished_files"]
        time.sleep(0.6)
        n2 = env.manager.snapshot(job["id"])["finished_files"]
        self.assertEqual(n1, n2, "progress while paused")
        env.manager.resume(job["id"])
        env.wait(job["id"])
        self.assertEqual(env.manager.snapshot(job["id"])["uploaded"], len(files))

    def test_backpressure_keeps_staging_small(self):
        env = Env(self.tmp, fetch_delay=0.0, staging_gb=0.0006)  # ~640 KB
        files = library(env.src, n_photos=10, n_videos=6)
        real = LocalFolder(env.dst_acc, env.config.sessions_dir, env.config)
        orig = real.upload
        peak = {"b": 0}

        def slow(local, remote):
            time.sleep(0.05)
            r = env.manager.runners.get(job["id"])
            if r:
                peak["b"] = max(peak["b"], r.staging_bytes)
            return orig(local, remote)

        real.upload = slow
        env.wrappers[env.dst_acc["id"]] = real
        job = env.job()
        snap = env.run(job["id"], timeout=120)
        self.assertEqual(snap["uploaded"], len(files))
        # limit + at most one in-flight batch of the largest files
        self.assertLess(peak["b"], 640_000 + 6 * 320_000)

    def test_album_organization(self):
        env = Env(self.tmp)
        write(env.src / "Urlaub/a.jpg", b"a" * 100)
        write(env.src / "Familie/b.jpg", b"b" * 100)
        snap = env.run(env.job(selection={"mode": "albums", "albums": ["Urlaub", "Familie"]}, org="albums")["id"])
        self.assertEqual(snap["uploaded"], 2)
        self.assertTrue((env.dst / "Backup/Urlaub/a.jpg").exists())
        self.assertTrue((env.dst / "Backup/Familie/b.jpg").exists())

    def test_placeholder_frees_space_and_keeps_size(self):
        p = self.tmp / "x.bin"
        write(p, os.urandom(2_000_000), mtime=1_600_000_000)
        before = p.stat()
        make_placeholder(p)
        after = p.stat()
        self.assertEqual(after.st_size, before.st_size)
        self.assertEqual(int(after.st_mtime), 1_600_000_000)
        self.assertLess(real_bytes(after), before.st_size // 2)


if __name__ == "__main__":
    unittest.main()
