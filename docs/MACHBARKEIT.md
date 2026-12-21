# CloudBridge – Technische Machbarkeitsprüfung

Stand: 21.12.2026. Alle Angaben stammen aus den offiziellen Projektseiten und Dokumentationen. Was nicht belegt werden konnte, ist als **ungeprüft** markiert und wird im ersten realen Testtransfer geklärt.

## 1. Quelle: iCloud Photos → `icloudpd`

| Prüfpunkt | Ergebnis |
|---|---|
| Version / Pflege | v1.36.2 vom 12.12.2026, aktiv gepflegt (Fix für Apples neuen 503-Fehler beim Login vom Dezember 2026) |
| iCloud **Photos** (nicht nur Drive) | Ja, über die iCloud-Web-Schnittstelle |
| Originaldateien | `--size original` (Standard); Live-Photo-Video über `--live-photo-size original` |
| RAW+JPEG | `--align-raw as-is` |
| Apple-2FA | Ja: `--mfa-provider console` oder `webui`. Sitzung gilt laut Doku ca. **2 Monate** |
| Advanced Data Protection (ADP) | Nur mit `--adp-web-access` **und** aktiviertem „Auf iCloud-Daten im Web zugreifen“ auf dem iPhone |
| Alben | `--list-albums`, `--album NAME` (mehrfach) |
| Ordnerstruktur | `--folder-structure` (Standard `{:%Y/%m/%d}`, oder `none`) |
| Portionsweise Übertragung | `--skip-created-before` / `--skip-created-after` → Abarbeitung Monat für Monat |
| Trockenlauf / Inventar | `--dry-run`, `--only-print-filenames`, `--auth-only` |
| Speicherlimit überschritten (108 GB bei 5-GB-Tarif) | **Ungeprüft**, in der Doku nicht beschrieben. Der erste Schritt im realen Test ist deshalb nur Anmeldung + Inventar. |
| 30.000+ Dateien | Keine dokumentierten Probleme gefunden, **ungeprüft** |

**Gefährliche Optionen von icloudpd, die das Backend fest sperrt** (Abbruch, falls sie jemals in einer Befehlszeile auftauchen):
`--keep-icloud-recent-days` (löscht in iCloud!), `--delete-after-download`, `--delete-list`, `--auto-delete`, `--prune-orphans`.
icloudpd arbeitet standardmäßig im Kopiermodus.

## 2. Ziel: Proton Drive

| Weg | Status | Bewertung |
|---|---|---|
| **rclone `protondrive`** | Inoffizielle, nachgebaute API. Laut rclone-Forum als *Tier 5 – deprecated, no maintainer* eingestuft (Issue #8873). Spätere Forenbeiträge melden ab v1.74 wieder erfolgreiche Integrationstests. Wiederkehrende Berichte über 2FA-Probleme, Upload-Fehler (422, 200501/2501) und Drosselung durch Proton. | Funktioniert eventuell, aber ohne Wartung. Nur als Alternative. |
| **Offizielle Proton Drive CLI** v0.9.0 (05.10.2026) | Von Proton, MIT-Lizenz, Linux-Binaries (x64/arm64), `--json`-Ausgabe, `filesystem upload … --conflict-strategy skip`. Basiert auf dem offiziellen SDK. | **Bevorzugt.** Offen: Die Anmeldung läuft über den Browser (`auth login`). Ob das auf einem Server ohne Bildschirm geht (z. B. Link auf dem iPhone öffnen), ist **ungeprüft**. Das SDK ist laut Proton „noch nicht für Drittanbieter-Produktion bereit“; Proton drosselt Konten mit ungewöhnlich hohem Datenverkehr. |
| Proton-Drive-iOS-App, Foto-Backup | Lädt Fotos aus der iPhone-Mediathek hoch. Ob sie Fotos verarbeitet, die nur in iCloud liegen, ist **ungeprüft**. | Wäre ohne Server möglich, erfüllt aber nicht „nicht alles auf dem iPhone zwischenspeichern“. |

Entscheidung: Upload-Modul austauschbar (`ProtonCLIUploader`, `RcloneUploader`). Der erste reale Test entscheidet, welches Modul verwendet wird.

## 3. Ende-zu-Ende-Verschlüsselung: Wo sind die Daten im Klartext?

1. **Apple → Server:** Ohne ADP hält Apple die Schlüssel. Fotos kommen per TLS als Originaldatei auf den Server.
2. **Auf dem Server:** Jede Datei liegt **unverschlüsselt im Staging-Ordner**, bis der Upload verifiziert ist. Danach wird sie gelöscht. Der Server speichert außerdem die iCloud-Sitzung und die Proton-Sitzung. Die Proton-Sitzung erlaubt das Entschlüsseln des Proton-Speichers. Wer den Server kontrolliert, hat also Zugriff auf beides.
3. **Server → Proton:** Der Proton-Client verschlüsselt die Datei *auf dem Server* mit den Proton-Schlüsseln und lädt sie dann hoch. Proton selbst sieht nur verschlüsselte Daten.

Folgerungen: Nur ein eigener Server, kein fremder Dienst. Verschlüsselte Festplatte bzw. Staging in `tmpfs`, wo möglich. Sitzungen nach Abschluss löschen (Funktion „Alle Konten trennen“).

## 4. Hosting

| Option | Eignung |
|---|---|
| Cloudflare Workers | **Ungeeignet** für den Transfer: begrenzte CPU-Zeit pro Anfrage, kein dauerhafter Prozess, kein lokaler Datenträger, kein Python oder icloudpd. |
| GitHub Actions | **Ungeeignet** als Transfer-Server: 6 h pro Job, nicht dafür vorgesehen. Wird nur für Build und Tests genutzt. |
| Oracle Cloud „Always Free“ (ARM) | Kostenlos und ausreichend (laut Oracle u. a. 200 GB Blockspeicher, großzügiges Datenvolumen). Die Registrierung erfordert eine **Kreditkarte zur Verifizierung**; Kapazität für ARM-Instanzen ist oft knapp. |
| Kleiner Cloud-Server mit Stundenabrechnung (z. B. Hetzner) | Zuverlässig. Bei ca. 4–5 €/Monat und Löschung nach 2–3 Tagen voraussichtlich **unter 1 €**. Aktuellen Preis **vor Buchung prüfen**. |

Speicherbedarf: Monatsweise Abarbeitung. Auf dem Server liegt maximal ein Monat plus Puffer. 40 GB Festplatte reichen, falls kein einzelner Monat größer ist (wird beim Inventar geprüft).

Dauer: Der Engpass ist der Proton-Upload inklusive Drosselung. Grobe Schätzung **1–3 Tage** für 107,9 GB, ungeprüft.

## 5. Architektur

```
iPhone (SwiftUI-App, nur Steuerung)
   │  HTTPS + Bearer-Token (Token in der Keychain)
   ▼
Server (Docker): Caddy (TLS) → API (Python/FastAPI) → Job-Warteschlange (SQLite)
                                   ├─ Quelle: icloudpd (Monat für Monat in /staging)
                                   ├─ Ziel:   Proton CLI | rclone
                                   └─ Prüfen: Größe + SHA-256 je Datei, Stichproben-Download
```
