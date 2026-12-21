# Installation & Bedienung

Alles lässt sich vom iPhone aus erledigen.

## 1. App installieren

1. Die IPA `CloudBridge.ipa` gibt es auf zwei Wegen: Sie wird direkt auf dem iPhone gebaut (Foundry/Henge). Oder du lädst sie in GitHub unter **Actions → „iOS – unsignierte IPA“ → Artifacts** herunter.
2. Mit deinem Sideloading-Tool (z. B. SideStore, AltStore, Sideloadly) signieren und installieren. Dafür reicht eine kostenlose Apple-ID; eine bezahlte Entwicklermitgliedschaft ist nicht nötig.

## 2. Server einrichten

Empfohlen: kleiner Linux-Server, mind. 2 GB RAM und 40 GB Festplatte, Ubuntu 24.04.

1. Server beim Anbieter anlegen, aber **noch nicht** auf „Erstellen“ tippen.
2. In der App: **Neuen Server einrichten**.
3. Nur wenn das Repository privat ist: Auf github.com einen *Fine-grained personal access token* anlegen. Nur das Repository `CloudBridge-iOS`, Berechtigung *Contents: Read-only*, Ablauf 7 Tage. Den Token in der App eintragen. Bei einem öffentlichen Repository bleibt das Feld leer.
4. **Cloud-Config kopieren** und beim Anbieter unter „Cloud config“ / „User data“ einfügen. Dann den Server erstellen.
5. Nach ca. 10 Minuten die IPv4-Adresse in der App eingeben und **Verbindung prüfen**.
6. Falls du einen GitHub-Token verwendet hast: danach auf github.com löschen. Er wird nur einmal zum Herunterladen gebraucht.

Die App erzeugt das API-Token selbst und speichert es in der Keychain. Der Server erhält nur den SHA-256-Hash. HTTPS kommt automatisch von Let's Encrypt über `<IP-mit-Bindestrichen>.sslip.io`.

## 3. Konten verbinden

**Speicher → +**

- **iCloud Fotos:** Apple-ID und Passwort eingeben, dann den Code von deinem Apple-Gerät. Ist der *Erweiterte Datenschutz* aktiv, vorher auf dem iPhone „Auf iCloud-Daten im Web zugreifen“ einschalten.
- **Proton Drive (offizielle CLI):** Die App zeigt einen Anmeldelink. Öffnen, anmelden, dann **Anmeldung prüfen**.
- **Proton Drive (rclone):** Die Alternative, falls die CLI-Anmeldung auf dem Server nicht klappt. Passwort und aktuellen 2FA-Code eingeben.

## 4. Testtransfer (Pflicht vor dem Gesamttransfer)

**Transfer → Testtransfer**: 8 neueste Fotos und 2 Videos, Ziel z. B. `iCloud Fotos Test`. Danach in Proton Drive prüfen, ob die Dateien sich öffnen lassen und die volle Größe haben. In der App unter **Bericht** sollte „SHA-256 zurückgelesen“ erscheinen.

## 5. Gesamte Mediathek

**Transfer → Gesamte Fotomediathek → Starten.** Danach kann die App geschlossen werden. Bei Abschluss, Fehlern oder nötiger Neuanmeldung erscheint eine Mitteilung. Wann iOS die App im Hintergrund nachsehen lässt, entscheidet iOS selbst.

Wenn eine Anmeldung abläuft (Apple-Sitzungen gelten ca. 2 Monate, nach einem Server-Neustart ist das Passwort erneut nötig), wartet die Übertragung. Dann im Konto **Erneut anmelden** und in der Übertragung **Fortsetzen**.

## 6. Aufräumen

Einstellungen → **Alle Konten trennen und Sitzungen löschen**. Danach den Server beim Anbieter löschen, damit keine weiteren Kosten entstehen.

## Manuelle Server-Installation (optional, mit SSH)

```sh
git clone https://github.com/<user>/CloudBridge-iOS.git && cd CloudBridge-iOS/backend
cp .env.example .env   # CB_DOMAIN setzen
docker compose build
docker compose run --rm api init-token   # Token einmalig anzeigen
docker compose up -d
```
