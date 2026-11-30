import Foundation

/// Appearance options for the in-app font-size / appearance controls
/// (2026-11-30, D group). Pure Foundation on purpose: this file lives in
/// Core/, so the unit-test bundle (which compiles Core/ directly, no app
/// target) can cover the mappings. The SwiftUI rendering lives in
/// Features/Settings/AppearanceSettingsView.swift; ScholarFeedApp.swift
/// reads the same @AppStorage keys and applies them at the scene root.
///
/// Keys are the single source of truth — Settings, the view and the app
/// all use `AppearanceSettings.fontSizeKey` / `.appearanceKey`, never a
/// re-typed string literal, so a typo cannot silently split the setting
/// in two.
enum AppearanceSettings {
    /// @AppStorage key for the font-size choice (`FontSizeOption` raw value).
    static let fontSizeKey = "scholarfeed.fontSize"
    /// @AppStorage key for the appearance choice (`AppearanceOption` raw value).
    static let appearanceKey = "scholarfeed.appearance"
}

/// In-app font size. The scale is relative to the system dynamic-type
/// size the user already has: it multiplies the app's base text, it does
/// not replace the system accessibility sizes. The scene maps these to
/// DynamicTypeSize (.medium / .large / .xLarge) in AppearanceSettingsView.
enum FontSizeOption: String, CaseIterable, Sendable {
    case small = "small"
    case standard = "standard"
    case large = "large"

    var displayName: String {
        switch self {
        case .small: return "小"
        case .standard: return "标准"
        case .large: return "大"
        }
    }

    /// Relative text scale. Standard is 1.0 by definition; small/large
    /// are symmetric ±15% steps so toggling twice returns to standard.
    var scale: Double {
        switch self {
        case .small: return 0.85
        case .standard: return 1.0
        case .large: return 1.15
        }
    }
}

/// In-app appearance. `prefersDark` is nil for "follow system" — the
/// scene then passes nil to `.preferredColorScheme`, which is the only
/// value that means "system". Light/dark map to false/true.
enum AppearanceOption: String, CaseIterable, Sendable {
    case system = "system"
    case light = "light"
    case dark = "dark"

    var displayName: String {
        switch self {
        case .system: return "跟随系统"
        case .light: return "浅色"
        case .dark: return "深色"
        }
    }

    /// nil = follow system; otherwise the forced dark-mode preference.
    var prefersDark: Bool? {
        switch self {
        case .system: return nil
        case .light: return false
        case .dark: return true
        }
    }
}
