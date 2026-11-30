import SwiftUI
import UIKit

/// Plugins list (Settings → 插件). One card per plugin: what it does,
/// whether it is connected, on or off — plus add / delete / enable /
/// disable / disconnect.
///
/// Keys are pasted here and saved to the Keychain only
/// (`scholarfeed-plugin-<id>-api-key`); they are never shown back, never
/// written to UserDefaults, and never hard-coded. Without a key (Exa,
/// Zotero) or without a vault (Obsidian) the card says 未连接 in Chinese
/// and the plugin does not pretend to work.
///
/// Local state lives in PluginRegistry (UserDefaults overrides over the
/// bundled Plugins.json catalogue). When a backend is configured in
/// Settings, list / toggle / add / delete are also pushed to
/// /api/v1/plugins best-effort; a failed push only shows a note — the
/// local change stays.
struct PluginListView: View {
    @State private var registry = PluginRegistry()
    @AppStorage("scholarfeed.backendBaseURL") private var backendBaseURL = ""
    @Environment(\.openURL) private var openURL

    @State private var isShowingAdd = false
    @State private var pluginToDelete: Plugin?
    @State private var isSyncing = false

    var body: some View {
        Group {
            if registry.plugins.isEmpty {
                // Empty state replaces the whole List: a
                // ContentUnavailableView nested inside a List Section
                // rendered as a cramped row, not an empty state.
                VStack(spacing: 12) {
                    ContentUnavailableView("暂无插件",
                                           systemImage: "puzzlepiece",
                                           description: Text("点右上角添加，从插件清单选一个，或自定义加一个。"))
                    if let catalogueError = registry.catalogueError {
                        Text(catalogueError).font(.caption).foregroundStyle(.secondary)
                    }
                    if let lastError = registry.lastError {
                        Text(lastError).font(.caption).foregroundStyle(.secondary)
                    }
                    Button("添加插件") { isShowingAdd = true }
                        .buttonStyle(.borderedProminent)
                }
                .padding()
            } else {
                List {
                    if isSyncing {
                        Section { ProgressView("正在同步插件…") }
                    }
                    // Catalogue load failure is shown, not swallowed: the list
                    // still shows the 3 fallback plugins, and this line says why.
                    if let catalogueError = registry.catalogueError {
                        Section { Text(catalogueError).font(.caption).foregroundStyle(.secondary) }
                    }
                    if let lastError = registry.lastError {
                        Section { Text(lastError).font(.caption).foregroundStyle(.secondary) }
                    }
                    Section("已安装") {
                        ForEach(registry.plugins) { plugin in
                            PluginCardView(plugin: plugin, registry: registry,
                                           backendBaseURL: backendBaseURL,
                                           openURL: openURL,
                                           onDelete: { pluginToDelete = plugin })
                        }
                    }
                    Section {
                        Button("添加插件") { isShowingAdd = true }
                    }
                }
                .scrollDismissesKeyboard(.interactively)
            }
        }
        .navigationTitle("插件")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("添加") { isShowingAdd = true }
            }
        }
        .sheet(isPresented: $isShowingAdd) {
            AddPluginSheet(registry: registry, backendBaseURL: backendBaseURL,
                           isPresented: $isShowingAdd)
        }
        .confirmationDialog("删除插件？", isPresented: Binding(
            get: { pluginToDelete != nil },
            set: { if !$0 { pluginToDelete = nil } }
        )) {
            Button("删除", role: .destructive) {
                if let plugin = pluginToDelete {
                    delete(plugin)
                    pluginToDelete = nil
                }
            }
            Button("取消", role: .cancel) { pluginToDelete = nil }
        } message: {
            Text(pluginToDelete.map { "将删除「\($0.name)」，已保存的 Key 也会一并清除。" } ?? "")
        }
        .onAppear {
            registry.refreshKeyPresence { id in
                // A blank / whitespace-only value in the Keychain is not
                // a key: it must not make the card claim 已连接.
                !(KeychainHelper.shared.read(service: "scholarfeed-plugin-\(id)-api-key") ?? "")
                    .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            }
            if !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                Task {
                    isSyncing = true
                    await registry.refreshFromBackend(baseURL: backendBaseURL)
                    isSyncing = false
                }
            }
        }
    }

    private func delete(_ plugin: Plugin) {
        KeychainHelper.shared.delete(service: "scholarfeed-plugin-\(plugin.id)-api-key")
        registry.remove(id: plugin.id)
        Task {
            await registry.pushToBackend(baseURL: backendBaseURL,
                                         path: "/api/v1/plugins/\(plugin.id)",
                                         method: "DELETE")
        }
    }
}

// MARK: - One plugin card

private struct PluginCardView: View {
    var plugin: Plugin
    var registry: PluginRegistry
    var backendBaseURL: String
    var openURL: OpenURLAction
    var onDelete: () -> Void

    @State private var keyText = ""
    @State private var keySavedMessage: String?
    @State private var vaultText = ""
    @State private var vaultSavedMessage: String?
    @State private var userIDText = ""
    @State private var userIDSavedMessage: String?
    @State private var obsidianOpenMessage: String?
    /// Toggle sync debounce: rapid flips only push the last state.
    @State private var toggleSyncTask: Task<Void, Never>?
    @FocusState private var focusedField: CardField?

    private enum CardField: Hashable {
        case key, vault, userID
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(plugin.name).font(.headline)
                    Text("\(plugin.pluginTypeLabel) · \(plugin.authLabel)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Toggle("", isOn: Binding(
                    get: { plugin.enabled },
                    set: { enabled in
                        registry.setEnabled(id: plugin.id, enabled: enabled)
                        // 500ms 防抖再同步：连拨多次只发最后一次状态。
                        toggleSyncTask?.cancel()
                        toggleSyncTask = Task {
                            try? await Task.sleep(nanoseconds: 500_000_000)
                            guard !Task.isCancelled else { return }
                            await registry.pushToBackend(
                                baseURL: backendBaseURL,
                                path: "/api/v1/plugins/\(plugin.id)/\(enabled ? "enable" : "disable")",
                                method: "POST")
                        }
                    }
                ))
                .labelsHidden()
            }
            Text(plugin.description).font(.subheadline)
            if !plugin.capabilities.isEmpty {
                Text(plugin.capabilities.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Label(plugin.connectionLabel,
                  systemImage: plugin.connected ? "checkmark.circle.fill" : "exclamationmark.circle")
                .font(.caption)
                .foregroundStyle(plugin.connected ? .green : .orange)
            if !plugin.statusReason.isEmpty {
                Text(plugin.statusReason).font(.caption).foregroundStyle(.secondary)
            }
            if plugin.requiresKey {
                keySection
            }
            if plugin.id == "obsidian" {
                obsidianSection
            }
            if plugin.id == "zotero" {
                zoteroSection
            }
            HStack {
                if plugin.hasKey {
                    Button("断开") {
                        KeychainHelper.shared.delete(service: "scholarfeed-plugin-\(plugin.id)-api-key")
                        registry.disconnect(id: plugin.id)
                        Task {
                            await registry.pushToBackend(
                                baseURL: backendBaseURL,
                                path: "/api/v1/plugins/\(plugin.id)/disconnect",
                                method: "POST")
                        }
                    }
                }
                Spacer()
                Button("删除", role: .destructive) { onDelete() }
            }
            .font(.caption)
        }
        .padding(.vertical, 4)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("完成") { focusedField = nil }
            }
        }
        .onAppear {
            vaultText = plugin.config["vault"] ?? ""
            userIDText = plugin.config["user_id"] ?? ""
        }
    }

    // MARK: Key entry (Keychain only, never echoed back)

    private var keySection: some View {
        VStack(alignment: .leading, spacing: 6) {
            if plugin.hasKey {
                Text("Key 已保存，不回显；重新粘贴可替换。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            SecureField("粘贴 API Key", text: $keyText)
                .focused($focusedField, equals: .key)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            HStack {
                Button("保存 Key 到钥匙串") {
                    // Trim: a whitespace-only paste is not a key and must
                    // not make the card claim 已连接.
                    let cleanKey = keyText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !cleanKey.isEmpty else {
                        keySavedMessage = "Key 为空，未保存。"
                        return
                    }
                    KeychainHelper.shared.save(cleanKey, service: "scholarfeed-plugin-\(plugin.id)-api-key")
                    keyText = ""
                    keySavedMessage = "已保存到钥匙串。"
                    registry.refreshKeyPresence { id in
                        !(KeychainHelper.shared.read(service: "scholarfeed-plugin-\(id)-api-key") ?? "")
                            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    }
                }
                // Whitespace-only pastes used to pass the disabled check
                // (keyText itself was non-empty) and then silently do
                // nothing; the guard above now says so instead.
                .disabled(keyText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                if let keySavedMessage {
                    Text(keySavedMessage).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    // MARK: Obsidian vault config + export test

    private var obsidianSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("Obsidian vault 名称", text: $vaultText)
                .focused($focusedField, equals: .vault)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            HStack {
                Button("保存 vault") {
                    let clean = vaultText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !clean.isEmpty else {
                        vaultSavedMessage = "vault 名称为空，未保存。"
                        return
                    }
                    registry.setConfig(id: plugin.id, key: "vault", value: clean)
                    vaultSavedMessage = "vault 已保存。"
                }
                .disabled(vaultText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                if let vaultSavedMessage {
                    Text(vaultSavedMessage).font(.caption).foregroundStyle(.secondary)
                }
            }
            if plugin.connected {
                Button("在 Obsidian 中新建测试笔记") {
                    if let url = registry.obsidianExportURL(
                        title: "ScholarFeed 测试",
                        body: "这是一条来自 ScholarFeed 的测试笔记。") {
                        // canOpenURL needs the obsidian scheme in
                        // LSApplicationQueriesSchemes (Info.plist).
                        // Without the check, tapping with Obsidian not
                        // installed silently does nothing.
                        if UIApplication.shared.canOpenURL(url) {
                            obsidianOpenMessage = nil
                            openURL(url)
                        } else {
                            obsidianOpenMessage = "未能打开 Obsidian：请确认已安装 Obsidian，再重试。"
                        }
                    }
                }
                if let obsidianOpenMessage {
                    Text(obsidianOpenMessage).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    // MARK: Zotero user-id config

    private var zoteroSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("Zotero 用户 ID", text: $userIDText)
                .focused($focusedField, equals: .userID)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Text("用户 ID 在 zotero.org/settings/keys 页面可见。")
                .font(.caption)
                .foregroundStyle(.secondary)
            HStack {
                Button("保存用户 ID") {
                    let clean = userIDText.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !clean.isEmpty else {
                        userIDSavedMessage = "用户 ID 为空，未保存。"
                        return
                    }
                    registry.setConfig(id: plugin.id, key: "user_id", value: clean)
                    userIDSavedMessage = "用户 ID 已保存。"
                }
                .disabled(userIDText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                if let userIDSavedMessage {
                    Text(userIDSavedMessage).font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}

// MARK: - Add plugin sheet

private struct AddPluginSheet: View {
    var registry: PluginRegistry
    var backendBaseURL: String
    @Binding var isPresented: Bool

    @State private var customName = ""
    @State private var customType = "search"
    @State private var customEntryURL = ""
    @State private var customDescription = ""
    @State private var addError: String?
    @FocusState private var isCustomFieldFocused: Bool

    private let customTypes = ["search", "notes", "reference", "other"]

    var body: some View {
        NavigationStack {
            Form {
                Section("插件清单") {
                    if registry.availableBuiltins.isEmpty {
                        Text("全部插件已安装。").font(.caption).foregroundStyle(.secondary)
                    }
                    ForEach(registry.availableBuiltins) { plugin in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(plugin.name).font(.headline)
                                Text(plugin.description).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Button("添加") {
                                registry.installBuiltin(id: plugin.id)
                                Task {
                                    let payload = try? JSONSerialization.data(
                                        withJSONObject: ["builtin_id": plugin.id])
                                    await registry.pushToBackend(
                                        baseURL: backendBaseURL,
                                        path: "/api/v1/plugins/", method: "POST", body: payload)
                                }
                                isPresented = false
                            }
                        }
                    }
                }
                Section("自定义插件") {
                    TextField("名字", text: $customName)
                        .focused($isCustomFieldFocused)
                    Picker("类型", selection: $customType) {
                        ForEach(customTypes, id: \.self) { Text(Plugin.pluginTypeLabel(for: $0)).tag($0) }
                    }
                    TextField("入口地址，如 https://example.org/search", text: $customEntryURL)
                        .focused($isCustomFieldFocused)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("描述（可选）", text: $customDescription)
                        .focused($isCustomFieldFocused)
                    if let addError {
                        Text(addError).font(.caption).foregroundStyle(.red)
                    }
                    Button("添加自定义插件") {
                        guard let created = registry.addCustom(
                            name: customName, type: customType,
                            entryURL: customEntryURL, description: customDescription) else {
                            addError = "添加失败：名字、类型、入口地址都要填，且名字不能与已有插件重复。"
                            return
                        }
                        Task {
                            let payload = try? JSONSerialization.data(withJSONObject: [
                                "name": created.name, "type": created.pluginType,
                                "entry_url": created.entryURL,
                                "description": created.description,
                            ])
                            await registry.pushToBackend(
                                baseURL: backendBaseURL,
                                path: "/api/v1/plugins/", method: "POST", body: payload)
                        }
                        isPresented = false
                    }
                    .disabled(customName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                              || customEntryURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .navigationTitle("添加插件")
            .navigationBarTitleDisplayMode(.inline)
            .scrollDismissesKeyboard(.interactively)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("完成") { isCustomFieldFocused = false }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("取消") { isPresented = false }
                }
            }
        }
    }
}
