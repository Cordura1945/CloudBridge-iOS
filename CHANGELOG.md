# Changelog

## 0.1.0 (Build 2) – 2026-12-21

- Server einrichten: Der GitHub-Token ist nur noch bei einem privaten Repository nötig. Öffentliche Repositories klont der Server ohne Token.

## 0.1.0 – 2026-12-21

Erste Version: iCloud Fotos → Proton Drive.

- Backend: Job-Engine mit Streaming, Backpressure, Sparse-Platzhaltern, Wiederaufnahme, Duplikat- und Konflikterkennung sowie Größen- und SHA-256-Verifikation
- Quelle: iCloud Fotos über icloudpd 1.36.2 (Originale, Live Photos, Apple-2FA)
- Ziele: Proton Drive über die offizielle CLI 0.9.0 oder über rclone (Alternative)
- API: HTTPS hinter Caddy, Bearer-Token, Sperre nach Fehlversuchen, Endpunkte für Konten, Jobs, Berichte und Einstellungen
- iOS-App: Übersicht, Cloud-Speicher, Transfer-Assistent mit Testtransfer, Live-Ansicht, Verlauf und Abschlussbericht, Einstellungen, Server-Einrichtung per Cloud-Config; Dark und Light Mode
- 18 automatische Tests (synthetische Dateien)
