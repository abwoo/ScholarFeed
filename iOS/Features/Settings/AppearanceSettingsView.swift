import SwiftUI

/// In-app font-size / appearance controls (2026-11-30, D group).
///
/// Font size: small / standard / large — a relative scale on top of the
/// system dynamic-type size, not a replacement for it (accessibility
/// sizes still come from the system). Appearance: follow system / light /
/// dark. Both apply immediately and persist via @AppStorage; the scene
/// root in ScholarFeedApp.swift reads the same keys and applies
/// `.preferredColorScheme` + `.dynamicTypeSize`, so the choice survives
/// relaunch and covers every tab, including Reader.
///
/// This view is NOT linked from SettingsView.swift yet: the coordinator
/// merges the 3-line NavigationLink (see the D-group report) to avoid
/// two groups editing SettingsView.swift at once. Until then it is
/// reachable only once the link lands — the view itself is complete.
struct AppearanceSettingsView: View {
    @AppStorage(AppearanceSettings.fontSizeKey) private var fontSizeRaw = FontSizeOption.standard.rawValue
    @AppStorage(AppearanceSettings.appearanceKey) private var appearanceRaw = AppearanceOption.system.rawValue

    var body: some View {
        Form {
            Section("字体大小") {
                Picker("字体大小", selection: $fontSizeRaw) {
                    ForEach(FontSizeOption.allCases, id: \.self) { option in
                        Text(option.displayName).tag(option.rawValue)
                    }
                }
                .pickerStyle(.segmented)
                Text("在系统字号的基础上整体放大或缩小，不影响系统的无障碍大字号。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Section("外观") {
                Picker("外观", selection: $appearanceRaw) {
                    ForEach(AppearanceOption.allCases, id: \.self) { option in
                        Text(option.displayName).tag(option.rawValue)
                    }
                }
                .pickerStyle(.segmented)
                Text("“跟随系统”时随 iOS 的浅色/深色切换；选“浅色”或“深色”则固定，不跟系统走。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Section("预览") {
                Text("闭环脑机接口的 EEG 解码")
                    .font(.headline)
                Text("这是一段预览文字。改完上面两项，这里立刻跟着变；切到 Today 或 Reader 也是同样的字号与深浅。")
                    .font(.body)
                    .foregroundStyle(.secondary)
            }

            Section {
                Button("恢复默认（标准字号、跟随系统）") {
                    fontSizeRaw = FontSizeOption.standard.rawValue
                    appearanceRaw = AppearanceOption.system.rawValue
                }
            }
        }
        .navigationTitle("字体与外观")
        .navigationBarTitleDisplayMode(.inline)
    }
}

// MARK: - Scene-level application (used by ScholarFeedApp.swift)

extension FontSizeOption {
    /// DynamicTypeSize the scene applies for this choice. Standard is
    /// `.large`, the system default — so "standard" means "exactly what
    /// iOS would do without this setting". Small/large step one size
    /// down/up from there.
    var dynamicTypeSize: DynamicTypeSize {
        switch self {
        case .small: return .medium
        case .standard: return .large
        case .large: return .xLarge
        }
    }
}

extension AppearanceOption {
    /// ColorScheme the scene passes to `.preferredColorScheme`.
    /// nil = follow system (the only value that means "system").
    var colorScheme: ColorScheme? {
        switch prefersDark {
        case nil: return nil
        case true: return .dark
        case false: return .light
        }
    }
}
