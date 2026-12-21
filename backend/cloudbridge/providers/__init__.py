"""Provider registry. To add a cloud (Google Drive, OneDrive, WebDAV, S3 …),
implement Source and/or Destination in a new module and register it here."""
from __future__ import annotations

from .base import Destination, Provider, ProviderError, Source
from .icloud import ICloudPhotos
from .local import LocalFolder
from .proton import ProtonDriveCLI, ProtonRclone

REGISTRY: dict[str, type[Provider]] = {
    cls.kind: cls for cls in (ICloudPhotos, ProtonDriveCLI, ProtonRclone, LocalFolder)
}


def provider_for(account: dict, sessions_dir, config) -> Provider:
    cls = REGISTRY.get(account["provider"])
    if not cls:
        raise ProviderError(f"Unbekannter Anbieter {account['provider']}")
    return cls(account, sessions_dir, config)


def describe() -> list[dict]:
    return [
        {"kind": c.kind, "name": c.display_name, "roles": list(c.roles), "login_fields": list(c.login_fields)}
        for c in REGISTRY.values()
    ]
