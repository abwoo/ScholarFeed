import SwiftUI

/// Settings: backend, AI filtering, digest size, account help.
/// AI filtering defaults OFF and is never silent: when on, TodayView shows
/// a note that filtering is active; filtered-out papers are never deleted,
/// they stay visible under Feeds.
struct SettingsView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.dismiss) private var dismiss
    @AppStorage("scholarfeed.backendBaseURL") private var storedBackendURL = ""
    @AppStorage("scholarfeed.aiFilteringEnabled") private var storedAIFiltering = false
    @AppStorage("scholarfeed.dailyDigestSize") private var storedDigestSize = 10
    @State private var backendToken = ""
    @State private var tokenMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("后端") {
                    TextField("后端地址，如 https://scholarfeed.example.com", text: $storedBackendURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("后端 Token（存入钥匙串）", text: $backendToken)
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
                    Text("未配置后端时，应用以本地 RSS 直拉模式工作。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("日报") {
                    Stepper("每天 \(storedDigestSize) 篇", value: $storedDigestSize, in: 8...12)
                    Text("按文献监控方案：每天 8–12 篇，前 3 篇值得精读。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("AI 筛选") {
                    Toggle("启用 AI 筛选/排序", isOn: $storedAIFiltering)
                    Text("关闭时显示全部订阅论文，不悄悄删任何一篇。开启时也只影响排序与标注，不删除订阅内容。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("订阅来源") {
                    Text("280 种期刊、520 个关键词（8 簇）由后端同步；OPML 导入/导出在 Feeds 页。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("关于") {
                    LabeledContent("版本", value: "0.1.0")
                    LabeledContent("最低系统", value: "iOS 26")
                    LabeledContent("数据存储", value: "SwiftData（本机）")
                    Text("ScholarFeed 不爬取 Google Scholar 网页、不绕过付费墙。付费论文只提供机构权限或 OA 入口。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .onAppear {
                storedBackendURL = appState.backendBaseURL
                storedAIFiltering = appState.aiFilteringEnabled
                storedDigestSize = appState.dailyDigestSize
            }
            .onChange(of: storedBackendURL) { _, newValue in appState.backendBaseURL = newValue }
            .onChange(of: storedAIFiltering) { _, newValue in appState.aiFilteringEnabled = newValue }
            .onChange(of: storedDigestSize) { _, newValue in appState.dailyDigestSize = newValue }
        }
    }
}
