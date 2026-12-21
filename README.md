# CloudBridge

Native iOS-App plus eigenes Backend, das Dateien **direkt von Cloud zu Cloud kopiert**. Version 0.1 überträgt **iCloud Fotos → Proton Drive**. Das iPhone steuert nur; die Übertragung läuft auf deinem eigenen Server weiter, auch wenn die App geschlossen oder das iPhone aus ist.

```
iPhone (SwiftUI)  ──HTTPS + Token──▶  Caddy (TLS) ─▶ API (Python) ─▶ Job-Engine (SQLite)
                                                       ├─ Quelle: icloudpd   (iCloud Fotos, Originale)
                                                       └─ Ziel:   Proton Drive CLI | rclone
```

## Grundsätze

- **Nur kopieren.** Löschende icloudpd-Optionen sind im Code gesperrt (`security.py`). Am Ziel wird nie überschrieben oder gelöscht.
- **Originalqualität.** `--size original`, Live-Photo-Videos in Original, RAW unverändert. Dateien werden nicht verändert, die EXIF-Daten bleiben erhalten.
- **Wenig Serverspeicher.** Streaming mit Backpressure: Nach dem verifizierten Upload wird jede Datei durch einen Sparse-Platzhalter ersetzt, der keinen Speicher belegt. Der Zwischenspeicher hat eine feste Obergrenze (Standard 20 GB).
- **Verifikation.** Jede Datei wird per Größe am Ziel geprüft. Stichproben werden zurückgeladen und per SHA-256 verglichen.
- **Fortsetzbar.** Der Zustand jeder Datei liegt in SQLite. Nach Abbruch, Neustart oder abgelaufener Sitzung wird nichts doppelt übertragen.

## Struktur

| Pfad | Inhalt |
|---|---|
| `ios/` | SwiftUI-App (iOS 17+), Keychain, HTTPS-Client |
| `backend/cloudbridge/` | API, Engine, Anbieter-Module (`providers/`) |
| `backend/tests/` | Automatische Tests mit synthetischen Dateien |
| `backend/Dockerfile`, `docker-compose.yml`, `Caddyfile` | Betrieb |
| `deploy/cloud-init.yaml` | Server-Einrichtung ohne Terminal |
| `project.yml` | XcodeGen-Spezifikation (CI baut daraus das Xcode-Projekt) |
| `henge-project.json` | Build direkt auf dem iPhone (Foundry/Henge) |
| `docs/MACHBARKEIT.md` | Technische Machbarkeitsprüfung mit Quellen |

Weiter: [INSTALLATION.md](INSTALLATION.md) · [SECURITY.md](SECURITY.md) · [HANDOVER.md](HANDOVER.md) · [CHANGELOG.md](CHANGELOG.md)

## Neue Anbieter

Ein Anbieter implementiert `Source` und/oder `Destination` (`backend/cloudbridge/providers/base.py`) und wird in `providers/__init__.py` registriert. Die App liest Anbieter und Anmeldefelder vom Server (`/api/v1/providers`). Für neue Anbieter muss die App also nicht angepasst werden.
