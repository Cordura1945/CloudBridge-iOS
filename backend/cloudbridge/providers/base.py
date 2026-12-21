"""Provider interfaces. A provider is either a Source (fills a staging folder)
or a Destination (receives files). New clouds plug in by implementing these
classes and registering them in providers/__init__.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


class ProviderError(RuntimeError):
    pass


class NeedsReauth(ProviderError):
    """The stored session expired; the user has to sign in again."""


@dataclass
class LoginResult:
    state: str  # connected | needs_mfa | needs_browser | needs_input | error
    message: str = ""
    url: str | None = None

    def to_dict(self) -> dict:
        return {"state": self.state, "message": self.message, "url": self.url}


@dataclass
class FetchPhase:
    """One run of the source tool, e.g. the whole library or one album."""
    name: str
    subdir: str  # where inside staging this phase writes
    options: dict[str, Any] = field(default_factory=dict)


class FetchHandle:
    """A running download process that can be paused (backpressure) and stopped."""

    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def stop(self) -> None: ...
    def running(self) -> bool: return False
    def error(self) -> str | None: return None
    def is_paused(self) -> bool: return False


class Provider:
    kind = "base"
    display_name = "Base"
    roles: tuple[str, ...] = ()
    login_fields: tuple[dict, ...] = ()

    def __init__(self, account: dict, sessions_dir: Path, config: Any):
        self.account = account
        self.sessions_dir = sessions_dir / account["id"]
        self.config = config

    # -- authentication -------------------------------------------------------
    def login(self, fields: dict) -> LoginResult:
        raise NotImplementedError

    def submit_code(self, code: str) -> LoginResult:
        raise ProviderError("Kein Bestätigungscode erwartet")

    def check(self) -> LoginResult:
        return LoginResult("connected")

    def disconnect(self) -> None:
        """Remove every stored session/credential for this account."""
        import shutil

        shutil.rmtree(self.sessions_dir, ignore_errors=True)

    def usage(self) -> dict | None:
        return None

    def browse(self, path: str) -> list[dict]:
        raise ProviderError("Durchsuchen wird von diesem Anbieter nicht unterstützt")


class Source(Provider):
    roles = ("source",)

    def albums(self) -> list[str]:
        return []

    def phases(self, selection: dict, organization: str) -> list[FetchPhase]:
        raise NotImplementedError

    def inventory(self, phase: FetchPhase, staging: Path) -> list[str]:
        """Relative paths (to staging) that the phase will produce."""
        raise NotImplementedError

    def start_fetch(self, phase: FetchPhase, staging: Path, log: Callable[[str], None]) -> FetchHandle:
        raise NotImplementedError


class Destination(Provider):
    roles = ("destination",)

    def stat_size(self, remote_path: str) -> int | None:
        """Size of the remote file, or None when it does not exist."""
        raise NotImplementedError

    def upload(self, local: Path, remote_path: str) -> None:
        """Upload without ever replacing an existing remote file."""
        raise NotImplementedError

    def download(self, remote_path: str, local: Path) -> None:
        raise NotImplementedError

    def invalidate(self, remote_dir: str) -> None:
        """Drop cached listings for a folder."""
