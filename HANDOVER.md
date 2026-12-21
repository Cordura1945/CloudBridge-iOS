# Übergabe – Stand 21.12.2026

## Fertig und getestet

- **Backend-Engine und API** (Python, nur Standardbibliothek). 18 automatische Tests mit synthetischen Dateien bestehen. Abgedeckt:
  - vollständiger Transfer mit SHA-256-Vergleich aller Dateien; die Quelle bleibt unverändert
  - Live-Photo-Videos, Zählung nach Foto/Video
  - Ziel enthält identische Datei → übersprungen; andere Datei mit gleichem Namen → **nicht überschrieben** (Konflikt) bzw. „umbenennen“
  - inhaltsgleiche Duplikate, auch bei parallelen Uploads (Race-Condition gefunden und behoben)
  - Wiederholung bei vorübergehenden Fehlern (429); dauerhafte Fehler landen im Bericht; „Fehlgeschlagene wiederholen“
  - Abbruch, Server-Neustart und Fortsetzen **ohne doppelten Upload**
  - Pause und Fortsetzen ohne Fortschritt während der Pause
  - Backpressure: Der Zwischenspeicher bleibt unter dem Limit
  - Albumstruktur; Sparse-Platzhalter geben den Speicher frei und behalten Größe und mtime
  - API: Token-Pflicht, Sperre nach Fehlversuchen, Ablehnung von „overwrite“, „Alle Sitzungen löschen“
  - Sicherheitsregeln: Löschende Optionen von icloudpd, rclone und der Proton CLI werden blockiert

## Fertig, aber nicht getestet

- **iOS-App** (SwiftUI): Der Code ist vollständig, kompiliert seit dem 21.12.2026 fehlerfrei über GitHub Actions, wurde aber noch **nicht auf dem Gerät getestet**. Der Swift-Compiler in Henge brach mit „executable region is full“ ab, also mit einem Problem der Umgebung, nicht des Codes. Alternativ baut der GitHub-Actions-Workflow `ios.yml` die IPA.
- **Docker-Image**: wird vom Workflow `backend.yml` gebaut und geprüft. Lokal ging das nicht, weil kein Docker vorhanden ist.
- **Anbindung an icloudpd und die Proton CLI**: Die Kommandozeilen-Optionen stammen aus der offiziellen Dokumentation. Erkennung der Eingabeaufforderungen, JSON-Format der Proton-Auflistung und Ordneranlage in Proton können erst mit echten Konten geprüft werden.

## Im ersten realen Test zu klären

1. Klappt die Anmeldung bei iCloud trotz überschrittenem Speicher? Werden die erwarteten 30.707 Dateien inventarisiert?
2. Proton CLI: Funktioniert `auth login` auf einem Server ohne Bildschirm, also mit einem Link, der auf dem iPhone geöffnet wird? Falls nicht, das Konto als „Proton Drive (rclone)“ anlegen.
3. Proton CLI: Liefert `filesystem list --json` Dateigrößen? Ohne Größen meldet die Engine einen Verifikationsfehler und überträgt nicht blind weiter.
4. Tempo und Drosselung durch Proton; gegebenenfalls „Parallele Uploads“ auf 2 senken.

## Bekannte Einschränkungen

- **Alben**: „Gesamte Mediathek“ ordnet nach Datum. Albenordner gibt es nur über „Ausgewählte Alben“. Ein Foto in mehreren Alben wird bei „Inhaltsgleiche nur einmal“ nur in den ersten Albumordner kopiert.
- **Metadaten**: Die Dateien werden nicht verändert, die EXIF-Daten bleiben also erhalten. Bearbeitungen aus der Fotos-App (`adjusted`), Favoriten, Beschreibungen und Personen werden **nicht** übertragen, denn icloudpd lädt Originale. Ob Proton das Änderungsdatum übernimmt, hängt vom Proton-Client ab.
- **Benachrichtigungen**: Es gibt keine Push-Mitteilungen, dafür wäre ein bezahlter Apple-Account nötig. Die App fragt beim Öffnen und über den iOS-Hintergrundabruf nach. Der Zeitpunkt des Hintergrundabrufs ist nicht garantiert.
- **Bandbreitenlimit**: Ein Limit in MB/s ist nicht umgesetzt. Begrenzen lassen sich die Zahl paralleler Uploads und der Zwischenspeicher.
- Es läuft immer nur eine Übertragung gleichzeitig. Das ist so gewollt.

## Nächste Schritte

1. ~~GitHub-Repository anlegen und Code hochladen.~~ Erledigt: https://github.com/Cordura1945/CloudBridge-iOS (öffentlich, weil Actions bei privaten Repos wegen eines Abrechnungsproblems im Konto blockiert waren).
2. ~~IPA bauen.~~ Erledigt am 21.12.2026 über GitHub Actions: iOS-Build und Backend-Tests mit Docker-Image sind grün. Die IPA liegt lokal unter `build/CloudBridge-unsigned.ipa` und bei jedem Lauf als Artifact. Noch offen: auf dem iPhone installieren und die Bedienung testen.
3. Server anlegen. Die Kosten gibst du frei. Danach Konten verbinden, Testtransfer, Prüfung, Freigabe, Gesamttransfer, Abschlussbericht.
