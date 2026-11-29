import SwiftUI

// MARK: - Colours (black / white / grey only, system colours)

enum SFColor {
    static let background = Color(.systemBackground)
    static let secondaryBackground = Color(.secondarySystemBackground)
    static let tertiaryBackground = Color(.tertiarySystemBackground)
    static let text = Color.primary
    static let secondaryText = Color.secondary
    static let separator = Color(.separator)
    static let accent = Color.primary          // no chromatic accent: black/white/grey only
    static let deepDiveMark = Color.primary    // "worth a deep read" uses a filled dot, not colour
}

// MARK: - Typography (system font only)

enum SFFont {
    static let paperTitle = Font.system(.headline, design: .default)
    static let paperTitleLarge = Font.system(.title3, design: .default).weight(.semibold)
    static let journal = Font.system(.subheadline, design: .default).weight(.medium)
    static let abstract = Font.system(.body, design: .default)
    static let caption = Font.system(.caption, design: .default)
    static let sectionTitle = Font.system(.title2, design: .default).weight(.bold)
}

// MARK: - Spacing

enum SFSpacing {
    static let cardPadding: CGFloat = 16
    static let sectionGap: CGFloat = 24
    static let itemGap: CGFloat = 12
}
