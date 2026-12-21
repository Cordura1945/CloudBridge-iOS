# Sicherheit & Datenschutz

## Harte Regeln im Code

| Regel | Umsetzung |
|---|---|
| Quelle wird nie verändert | `assert_safe_icloudpd` blockiert `--keep-icloud-recent-days`, `--delete-after-download`, `--delete-list`, `--auto-delete`, `--prune-orphans`, `--set-exif-datetime`. Getestet in `tests/test_api_security.py`. |
| Ziel wird nie überschrieben oder gelöscht | Vorabprüfung je Datei. Proton CLI nur mit `--conflict-strategy skip`, rclone nur `copyto --immutable`. `sync/move/delete/purge` sind gesperrt. Die API lehnt die Richtlinie „overwrite“ ab. |
| Keine Geheimnisse in Logs | Alle Prozessausgaben und Ereignisse laufen durch einen Redactor, der Passwörter durch `***` ersetzt. Die API protokolliert keine Anfragen. |
| Keine Geheimnisse in Git oder Builds | Das Repository enthält nur `.env.example`, ohne Werte. Die IPA enthält weder Server-Adresse noch Token. |

## Wo liegen welche Daten?

| Ort | Daten | Schutz |
|---|---|---|
| iPhone | Server-Adresse (UserDefaults), API-Token | Token nur in der Keychain (`ThisDeviceOnly`, nicht in iCloud-Schlüsselbund) |
| Server, Arbeitsspeicher | Apple-Passwort, ggf. Proton-Passwort | Nie auf Festplatte; Neustart = neu anmelden |
| Server, `/data/sessions/<konto>/` (0700) | iCloud-Sitzungscookies (icloudpd), Proton-Sitzung (CLI: `auth-session.json` im Modus `unsafe_file`; rclone: `rclone.conf` mit *verschleiertem* Passwort und Tokens) | Docker-Volume, nur root/Container; wird bei „Konto trennen“ gelöscht |
| Server, `/data/staging/<job>/` | **Unverschlüsselte Originaldateien**, bis sie verifiziert hochgeladen sind; danach Sparse-Platzhalter ohne Inhalt | Begrenzt durch `CB_STAGING_LIMIT_GB`; nach erfolgreichem Job vollständig gelöscht |
| Server, SQLite | Dateinamen, Größen, SHA-256, Status, Ereignisprotokoll | Keine Dateiinhalte, keine Passwörter; Token nur als Hash |

## Wo wird entschlüsselt und neu verschlüsselt?

1. **Apple → Server.** Ohne *Erweiterten Datenschutz* liegen die Schlüssel bei Apple. Apple liefert die Originaldatei per TLS aus. Ab hier ist die Datei auf dem Server im Klartext.
2. **Server.** Die Datei liegt kurz unverschlüsselt im Staging-Ordner. Dort wird sie gehasht und hochgeladen.
3. **Server → Proton.** Der Proton-Client verschlüsselt die Datei *auf dem Server* mit deinen Proton-Schlüsseln (OpenPGP, Ende-zu-Ende) und lädt sie hoch. Proton sieht nur Chiffretext.

Daraus folgt: Wer root-Zugriff auf den Server hat, kann während der Übertragung Fotos lesen. Mit der Proton-Sitzung könnte er auch deine Proton-Daten entschlüsseln. Deshalb gilt:
- Nur einen eigenen Server verwenden. Keine fremden Transferdienste.
- SSH nur mit Schlüssel. Die Firewall erlaubt nur die Ports 22, 80 und 443.
- Nach Abschluss die Konten trennen und den Server löschen.

## Netzwerk

- Die API ist nur über Caddy erreichbar: HTTPS mit Let's Encrypt und HSTS. Der API-Container hat keinen veröffentlichten Port.
- Jede Anfrage außer `/api/v1/health` braucht einen Bearer-Token. Der Server vergleicht in konstanter Zeit mit einem SHA-256-Hash.
- Nach 10 Fehlversuchen in 5 Minuten wird die IP gesperrt (429).
- Anfragen sind auf 64 KB begrenzt.
- Die App verbindet sich ausschließlich per `https`. Es gibt keine ATS-Ausnahme.

## Drittparteien

- **icloudpd** (MIT, Open Source): spricht direkt mit Apple.
- **Proton Drive CLI** (MIT, von Proton): spricht direkt mit Proton. Die Prüfsumme wird beim Image-Bau verifiziert.
- **rclone** (MIT): nur als Alternative.
- **sslip.io**: nur DNS-Auflösung des Hostnamens auf deine IP. Der Dienst sieht weder Inhalte noch Zugangsdaten.
- **Let's Encrypt**: stellt das TLS-Zertifikat aus.

Keine Werbung, kein Tracking, keine Analyse-SDKs.

## Schwachstellen melden

Bitte als privates Security Advisory im Repository melden.
