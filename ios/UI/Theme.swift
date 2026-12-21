import SwiftUI

/// CloudBridge's restrained palette: one ink-blue accent, warm neutrals,
/// semantic colors only where state matters.
enum Theme {
    static let accent = Color(light: 0x2445D6, dark: 0x7C95FF)
    static let accentSoft = Color(light: 0xE8ECFC, dark: 0x1D2440)
    static let canvas = Color(light: 0xF6F5F2, dark: 0x0C0D10)
    static let surface = Color(light: 0xFFFFFF, dark: 0x16181D)
    static let stroke = Color(light: 0xE6E3DD, dark: 0x262932)
    static let textSecondary = Color(light: 0x6B6862, dark: 0x9A9DA6)
    static let success = Color(light: 0x1F8A5B, dark: 0x4CC38A)
    static let warning = Color(light: 0xB86E00, dark: 0xF0A94B)
    static let danger = Color(light: 0xC23B32, dark: 0xFF7A70)

    static func stateColor(_ state: String) -> Color {
        switch state {
        case "connected", "completed", "done": return success
        case "running", "analyzing", "uploading": return accent
        case "paused", "interrupted", "completed_with_errors", "needs_mfa", "needs_browser", "needs_input",
             "needs_reauth", "skipped_conflict": return warning
        case "failed", "error", "cancelled": return danger
        default: return textSecondary
        }
    }
}

extension Color {
    init(light: UInt32, dark: UInt32) {
        self = Color(UIColor { trait in
            let v = trait.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: CGFloat((v >> 16) & 0xFF) / 255, green: CGFloat((v >> 8) & 0xFF) / 255,
                           blue: CGFloat(v & 0xFF) / 255, alpha: 1)
        })
    }
}

struct Card<Content: View>: View {
    var padding: CGFloat = 18
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) { content }
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Theme.stroke, lineWidth: 1))
    }
}

struct SectionTitle: View {
    let text: String
    var trailing: AnyView? = nil

    var body: some View {
        HStack {
            Text(text.uppercased())
                .font(.caption.weight(.semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.textSecondary)
            Spacer()
            if let trailing { trailing }
        }
        .padding(.horizontal, 4)
    }
}

struct StatusDot: View {
    let state: String
    @State private var pulse = false

    var body: some View {
        let animated = ["running", "analyzing", "uploading"].contains(state)
        Circle()
            .fill(Theme.stateColor(state))
            .frame(width: 8, height: 8)
            .overlay(
                Circle().stroke(Theme.stateColor(state).opacity(0.35), lineWidth: 6)
                    .scaleEffect(pulse ? 1.6 : 0.6).opacity(pulse ? 0 : 1)
                    .opacity(animated ? 1 : 0)
            )
            .onAppear {
                guard animated else { return }
                withAnimation(.easeOut(duration: 1.4).repeatForever(autoreverses: false)) { pulse = true }
            }
    }
}

struct StatePill: View {
    let text: String
    let state: String

    var body: some View {
        HStack(spacing: 6) {
            StatusDot(state: state)
            Text(text).font(.caption.weight(.medium))
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Theme.stateColor(state).opacity(0.12), in: Capsule())
        .foregroundStyle(Theme.stateColor(state))
    }
}

struct Metric: View {
    let label: String
    let value: String
    var tint: Color = .primary

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(value)
                .font(.system(.title3, design: .rounded).weight(.semibold))
                .monospacedDigit()
                .foregroundStyle(tint)
                .contentTransition(.numericText())
                .lineLimit(1)
                .minimumScaleFactor(0.7)
            Text(label).font(.caption).foregroundStyle(Theme.textSecondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct ProgressBar: View {
    let value: Double // 0...1

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(Theme.accentSoft)
                Capsule()
                    .fill(LinearGradient(colors: [Theme.accent.opacity(0.85), Theme.accent],
                                         startPoint: .leading, endPoint: .trailing))
                    .frame(width: max(8, geo.size.width * min(1, max(0, value))))
                    .animation(.smooth(duration: 0.6), value: value)
            }
        }
        .frame(height: 8)
    }
}

struct PrimaryButtonStyle: ButtonStyle {
    var tint: Color = Theme.accent

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.body.weight(.semibold))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 15)
            .background(tint, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .foregroundStyle(.white)
            .opacity(configuration.isPressed ? 0.85 : 1)
            .scaleEffect(configuration.isPressed ? 0.98 : 1)
            .animation(.snappy(duration: 0.15), value: configuration.isPressed)
    }
}

struct SecondaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.body.weight(.medium))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 13)
            .background(Theme.accentSoft, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .foregroundStyle(Theme.accent)
            .opacity(configuration.isPressed ? 0.8 : 1)
    }
}

struct ProviderGlyph: View {
    let provider: String
    var size: CGFloat = 36

    var body: some View {
        let (symbol, color): (String, Color) = {
            switch provider {
            case "icloud_photos": return ("photo.stack", Color(light: 0x2D7FF9, dark: 0x5AA0FF))
            case "proton_cli", "proton_rclone": return ("lock.shield", Color(light: 0x6D4AFF, dark: 0x9B85FF))
            case "local": return ("externaldrive", Theme.textSecondary)
            default: return ("cloud", Theme.accent)
            }
        }()
        Image(systemName: symbol)
            .font(.system(size: size * 0.45, weight: .medium))
            .foregroundStyle(color)
            .frame(width: size, height: size)
            .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: size * 0.3, style: .continuous))
    }
}

struct ErrorBanner: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.warning)
            Text(text).font(.subheadline)
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(Theme.warning.opacity(0.1), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

extension View {
    func screenBackground() -> some View {
        self.scrollContentBackground(.hidden).background(Theme.canvas.ignoresSafeArea())
    }
}
