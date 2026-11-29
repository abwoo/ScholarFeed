import SwiftUI

/// Liquid Glass helpers (iOS 26+). One place for every glass surface so the
/// look stays consistent: cards float on glass, controls use the system
/// glass effect, nothing else imitates glass with manual blur.
extension View {
    /// Standard glass card background.
    func glassCard() -> some View {
        self
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .stroke(Color.primary.opacity(0.08), lineWidth: 1)
            )
    }

    /// Interactive glass button / chip (iOS 26 glassEffect).
    func glassControl() -> some View {
        self.glassEffect(.regular, in: Capsule())
    }
}

/// Small "worth a deep read" marker: a filled dot + label, monochrome.
struct DeepDiveBadge: View {
    var body: some View {
        Label("值得精读", systemImage: "star.fill")
            .font(.caption.weight(.semibold))
            .foregroundStyle(.primary)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(.ultraThinMaterial, in: Capsule())
    }
}

/// Sample-data banner. Shown whenever the on-screen papers are placeholders.
struct SampleDataBanner: View {
    var body: some View {
        Label("示例数据，非实时检索结果", systemImage: "exclamationmark.triangle")
            .font(.caption.weight(.medium))
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(12)
            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

/// AI-summary provenance label: "based on abstract" vs "based on full text".
/// The Reader always shows one of these; it never presents an abstract-only
/// summary as if it came from the full text.
struct AISummaryProvenanceLabel: View {
    enum Basis { case abstractOnly, fullText }
    var basis: Basis

    var body: some View {
        Label(
            basis == .fullText ? "AI 摘要 · 基于全文" : "AI 摘要 · 基于摘要",
            systemImage: basis == .fullText ? "doc.text" : "doc.plaintext"
        )
        .font(.caption)
        .foregroundStyle(.secondary)
    }
}
