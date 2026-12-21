"""Runtime configuration, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Config:
    data_dir: Path
    staging_dir: Path
    host: str = "127.0.0.1"
    port: int = 8787
    trust_proxy: bool = False
    # Upper bound for real (non-placeholder) bytes in the staging folder.
    staging_limit_bytes: int = 20 * 1024**3
    parallel_uploads: int = 3
    max_retries: int = 6
    # Every Nth uploaded file is downloaded back and compared by SHA-256.
    verify_sample_every: int = 25
    retry_base_delay: float = 5.0
    test_fetch_delay: float = 0.0
    icloudpd_bin: str = "icloudpd"
    proton_cli_bin: str = "proton-drive"
    rclone_bin: str = "rclone"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "cloudbridge.sqlite3"

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @staticmethod
    def from_env() -> "Config":
        data = Path(_env("CB_DATA_DIR", "/data"))
        return Config(
            data_dir=data,
            staging_dir=Path(_env("CB_STAGING_DIR", str(data / "staging"))),
            host=_env("CB_HOST", "0.0.0.0"),
            port=int(_env("CB_PORT", "8787")),
            trust_proxy=_env("CB_TRUST_PROXY", "1") == "1",
            staging_limit_bytes=int(float(_env("CB_STAGING_LIMIT_GB", "20")) * 1024**3),
            parallel_uploads=int(_env("CB_PARALLEL_UPLOADS", "3")),
            max_retries=int(_env("CB_MAX_RETRIES", "6")),
            verify_sample_every=int(_env("CB_VERIFY_SAMPLE_EVERY", "25")),
            icloudpd_bin=_env("CB_ICLOUDPD_BIN", "icloudpd"),
            proton_cli_bin=_env("CB_PROTON_CLI_BIN", "proton-drive"),
            rclone_bin=_env("CB_RCLONE_BIN", "rclone"),
        )

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.staging_dir, self.sessions_dir):
            d.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass
