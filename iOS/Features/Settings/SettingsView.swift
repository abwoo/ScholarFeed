import SwiftUI

/// Settings: backend, AI filtering, account help.
/// AI filtering defaults OFF and is never silent: when on, TodayView shows
/// a note that filtering is active; filtered-out papers are never deleted,
/// they stay visible under Feeds.
/// 日报篇数不设上下限，由实际拉到的论文数决定，故此处无日报篇数设置。
struct SettingsView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.dismiss) private var dismiss
    @AppStorage("scholarfeed.backendBaseURL") private var storedBackendURL = ""
    @AppStorage("scholarfeed.aiFilteringEnabled") private var storedAIFiltering = false
    @State private var backendToken = ""
    @State private var tokenMessage: String?
    @FocusState private var isSettingsFieldFocused: Bool
    // Read-only count for the plugin row: the list itself owns its own
    // registry, this one only shows how many plugins are installed.
    @State private var pluginRegistry = PluginRegistry()

    var body: some View {
        NavigationStack {
            Form {
                // Plugins first, with a count: previously this row was
                // buried in the 4th section as a bare "插件" with no
                // count or state, and users scrolled past it.
                Section {
                    NavigationLink {
                        PluginListView()
                    } label: {
                        HStack {
                            Text("插件")
                            Spacer()
                            if pluginRegistry.plugins.count > 0 {
                                Text("\(pluginRegistry.plugins.count) 个插件")
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                Section("后端") {
                    TextField("后端地址，如 https://scholarfeed.example.com", text: $storedBackendURL)
                        .focused($isSettingsFieldFocused)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("后端 Token（存入钥匙串）", text: $backendToken)
                        .focused($isSettingsFieldFocused)
                    Button("保存 Token 到钥匙串") {
                        if backendToken.isEmpty {
                            tokenMessage = "Token 为空，未保存。"
                        } else {
                            KeychainHelper.shared.save(backendToken, service: "scholarfeed-backend-token")
                            backendToken = ""
                            tokenMessage = "已保存到钥匙串。"
                        }
                    }
                    if let tokenMessage { Text(tokenMessage).font(.caption).foregroundStyle(.secondary) }
                    Text("不填也能用，本地直拉 RSS。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("AI 筛选") {
                    Toggle("启用 AI 筛选/排序", isOn: $storedAIFiltering)
                    Text("只影响排序与标注，不删除订阅内容。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("AI 解读") {
                    NavigationLink("AI 解读设置", destination: AISettingsView())
                }
                Section("外观") {
                    NavigationLink("字体与外观") { AppearanceSettingsView() }
                }
                Section("关于") {
                    LabeledContent("版本", value: "0.1.0")
                    LabeledContent("最低系统", value: "iOS 26")
                    LabeledContent("数据存储", value: "SwiftData（本机）")
                }
            }
            .navigationTitle("设置")
            .navigationBarTitleDisplayMode(.inline)
            .scrollDismissesKeyboard(.interactively)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("完成") { isSettingsFieldFocused = false }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .onAppear {
                storedBackendURL = appState.backendBaseURL
                storedAIFiltering = appState.aiFilteringEnabled
                // Re-read after coming back from the plugin list, so the
                // count reflects installs / deletes made there.
                pluginRegistry.load()
            }
            .onChange(of: storedBackendURL) { _, newValue in appState.backendBaseURL = newValue }
            .onChange(of: storedAIFiltering) { _, newValue in appState.aiFilteringEnabled = newValue }
        }
    }
}
