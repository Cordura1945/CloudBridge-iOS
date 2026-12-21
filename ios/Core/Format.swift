import Foundation

enum Fmt {
    static func bytes(_ b: Int64?) -> String {
        guard let b else { return "–" }
        return ByteCountFormatter.string(fromByteCount: b, countStyle: .file)
    }

    static func bytes(_ b: Double) -> String { bytes(Int64(b)) }

    static func speed(_ bps: Double) -> String {
        bps <= 0 ? "–" : ByteCountFormatter.string(fromByteCount: Int64(bps), countStyle: .file) + "/s"
    }

    static func duration(_ seconds: Double?) -> String {
        guard let s = seconds, s.isFinite, s > 0 else { return "–" }
        let f = DateComponentsFormatter()
        f.allowedUnits = s >= 86400 ? [.day, .hour] : (s >= 3600 ? [.hour, .minute] : [.minute, .second])
        f.unitsStyle = .abbreviated
        f.calendar?.locale = Locale(identifier: "de_DE")
        return f.string(from: s) ?? "–"
    }

    static func number(_ n: Int) -> String {
        n.formatted(.number.locale(Locale(identifier: "de_DE")))
    }

    static func date(_ ts: Double?) -> String {
        guard let ts else { return "–" }
        return Date(timeIntervalSince1970: ts).formatted(
            .dateTime.day().month(.abbreviated).hour().minute().locale(Locale(identifier: "de_DE")))
    }

    static func jobState(_ s: String) -> String {
        switch s {
        case "created": return "Erstellt"
        case "analyzing": return "Analysiere Quelle"
        case "running": return "Läuft"
        case "paused": return "Pausiert"
        case "interrupted": return "Unterbrochen"
        case "needs_reauth": return "Anmeldung nötig"
        case "completed": return "Abgeschlossen"
        case "completed_with_errors": return "Mit Fehlern beendet"
        case "cancelled": return "Abgebrochen"
        case "failed": return "Fehlgeschlagen"
        default: return s
        }
    }

    static func accountState(_ s: String) -> String {
        switch s {
        case "connected": return "Verbunden"
        case "needs_mfa": return "Code erforderlich"
        case "needs_browser": return "Anmeldung im Browser"
        case "needs_input": return "Eingabe erforderlich"
        case "needs_reauth": return "Anmeldung abgelaufen"
        case "error": return "Fehler"
        default: return "Nicht verbunden"
        }
    }

    static func fileState(_ s: String) -> String {
        switch s {
        case "pending": return "Ausstehend"
        case "uploading": return "Wird übertragen"
        case "done": return "Übertragen"
        case "skipped_existing": return "Bereits vorhanden"
        case "skipped_conflict": return "Namenskonflikt"
        case "duplicate": return "Duplikat"
        case "failed": return "Fehlgeschlagen"
        default: return s
        }
    }

    static func organization(_ s: String) -> String {
        switch s {
        case "original": return "Originalstruktur (Jahr/Monat/Tag)"
        case "year": return "Nach Jahr"
        case "year_month": return "Nach Jahr und Monat"
        case "albums": return "Nach Alben"
        case "flat": return "Alle in einem Ordner"
        default: return s
        }
    }

    static func fetchState(_ s: String) -> String {
        switch s {
        case "downloading": return "Lädt aus Quelle"
        case "throttled": return "Wartet auf Uploads"
        case "paused": return "Pausiert"
        case "finished": return "Beendet"
        default: return "Bereit"
        }
    }
}
