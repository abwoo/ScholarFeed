import Foundation
import Observation

/// Plugin model + registry (Group B, 2026-11-30).
///
/// The catalogue is data, not code: `Plugins.json` in this same folder
/// (same field names as the backend `Backend/plugins/registry.json`).
/// A plugin is only a name + type + entry address (+ optional key/config)
/// in that record shape — there is no app-store / code-loading mechanism,
/// and no plugin here ever runs arbitrary third-party code.
///
/// This file is Foundation-only on purpose: `Core` is also compiled into
/// the Widgets and Tests targets, so it must not import KeychainHelper
/// (Persistence) or UIKit. Key presence is supplied by the view layer:
/// `PluginListView` reads the Keychain and calls `refreshKeyPresence`.
/// Backend sync is best-effort over URLSession; with no backend
/// configured everything works locally and nothing is faked.

// MARK: - Model

struct Plugin: Identifiable, Codable, Hashable, Sendable {
    var id: String
    var name: String
    var description: String
    var pluginType: String          // "type" in JSON
    var capabilities: [String]
    var auth: String                // "api_key" | "url_scheme" | "none"
    var entryURL: String            // "entry_url" in JSON
    var requiresKey: Bool
    var keyEnvVar: String?
    var configKeys: [String]
    // Runtime state (defaults when absent from JSON; the backend sends them).
    var enabled: Bool = false
    var isBuiltin: Bool = false
    var config: [String: String] = [:]
    var connected: Bool = false
    var connectionStatus: String = "not_connected"
    var statusReason: String = ""
    var hasKey: Bool = false

    enum CodingKeys: String, CodingKey {
        case id, name, description, capabilities, auth
        case pluginType = "type"
        case entryURL = "entry_url"
        case requiresKey = "requires_key"
        case keyEnvVar = "key_env_var"
        case configKeys = "config_keys"
        case enabled
        case isBuiltin = "is_builtin"
        case config, connected
        case connectionStatus = "connection_status"
        case statusReason = "status_reason"
        case hasKey = "has_key"
    }

    /// Human-readable connection line for the card. Never claims a
    /// connection that is not there: without a key / vault the reason
    /// says so in Chinese.
    var connectionLabel: String {
        connected ? "已连接" : "未连接"
    }

    var authLabel: String {
        switch auth {
        case "api_key": return "API Key"
        case "url_scheme": return "免 Key"
        default: return "无需凭证"
        }
    }

    /// 类型中文名：卡片与自定义类型 Picker 都显示这个，不直接显示
    /// "search" / "notes" / "reference" / "other" 英文原值。
    var pluginTypeLabel: String { Self.pluginTypeLabel(for: pluginType) }

    static func pluginTypeLabel(for type: String) -> String {
        switch type {
        case "search": return "搜索"
        case "notes": return "笔记"
        case "reference": return "文献"
        default: return "其他"
        }
    }
}

// MARK: - Registry

/// Installed plugins = builtin catalogue entries the user kept + custom
/// ones they added. Only the *overrides* (enabled/config/custom records)
/// are persisted in UserDefaults; the catalogue itself always comes from
/// `Plugins.json`, so editing the JSON is enough to change the catalogue.
///
/// Concurrency follows AppState's proven shape in this codebase:
/// `@Observable` with no actor isolation on the class (the view owns it
/// via @State and calls it from the main actor); no @MainActor on the
/// class, so `@State private var registry = PluginRegistry()` compiles
/// exactly like `@State private var appState = AppState()`.
@Observable
final class PluginRegistry {
    var plugins: [Plugin] = []
    /// Last backend-sync failure, in Chinese (nil when the last sync
    /// worked or no backend is configured). Local state is never wiped
    /// by a failed sync.
    var lastError: String?
    /// Why the bundled catalogue could not be read, in Chinese (nil
    /// when Plugins.json loaded fine). The list shows the built-in
    /// fallback records instead — never an empty list with no reason.
    var catalogueError: String?

    private static let overridesKey = "scholarfeed.plugins.overrides"

    private struct Overrides: Codable {
        var enabled: [String: Bool] = [:]
        var config: [String: [String: String]] = [:]
        var removedBuiltinIDs: [String] = []
        var custom: [Plugin] = []
    }

    private var overrides = Overrides()

    init() {
        load()
    }

    // MARK: - Loading

    /// The three plugins the app ships with, as code (not a file read):
    /// the fallback when `Plugins.json` is missing or malformed. Kept
    /// byte-identical in meaning to the JSON catalogue — same ids, names,
    /// descriptions, types, capabilities, auth and entry URLs — so the
    /// list never goes empty because a data file failed to load.
    static func fallbackCatalogue() -> [Plugin] {
        [
            Plugin(id: "exa", name: "Exa",
                   description: "学术搜索与全文抓取：用自然语言搜论文与网页，并抓取全文供 AI 解读使用。",
                   pluginType: "search", capabilities: ["学术搜索", "抓取全文"],
                   auth: "api_key", entryURL: "https://api.exa.ai",
                   requiresKey: true, keyEnvVar: "EXA_API_KEY", configKeys: []),
            Plugin(id: "obsidian", name: "Obsidian",
                   description: "把解读好的笔记导出到你的 Obsidian vault，用 obsidian:// URL scheme 打开或新建笔记。",
                   pluginType: "notes", capabilities: ["导出解读笔记到 vault"],
                   auth: "url_scheme", entryURL: "obsidian://",
                   requiresKey: false, keyEnvVar: nil, configKeys: ["vault"]),
            Plugin(id: "zotero", name: "Zotero",
                   description: "把论文与引用存进你的 Zotero 文库，走 Zotero Web API。",
                   pluginType: "reference", capabilities: ["保存论文", "保存引用"],
                   auth: "api_key", entryURL: "https://api.zotero.org",
                   requiresKey: true, keyEnvVar: "ZOTERO_API_KEY", configKeys: ["user_id"]),
        ]
    }

    /// Bundled catalogue, decoded from Plugins.json. On any failure
    /// (file missing, unreadable, malformed) returns the built-in
    /// fallback records plus a Chinese reason in `error` — never an
    /// empty list with no explanation.
    static func loadCatalogue() -> (plugins: [Plugin], error: String?) {
        guard let url = Bundle.main.url(forResource: "Plugins", withExtension: "json") else {
            return (fallbackCatalogue(), "插件清单文件未找到，已显示预置的 3 个插件。")
        }
        guard let data = try? Data(contentsOf: url),
              let file = try? JSONDecoder().decode(PluginCatalogueFile.self, from: data) else {
            return (fallbackCatalogue(), "插件清单文件解析失败，已显示预置的 3 个插件。")
        }
        return (file.plugins, nil)
    }

    private struct PluginCatalogueFile: Decodable {
        var plugins: [Plugin]
    }

    func load() {
        if let data = UserDefaults.standard.data(forKey: Self.overridesKey),
           let saved = try? JSONDecoder().decode(Overrides.self, from: data) {
            overrides = saved
        }
        let catalogue = Self.loadCatalogue()
        catalogueError = catalogue.error
        var installed = catalogue.plugins.filter { !overrides.removedBuiltinIDs.contains($0.id) }
        for index in installed.indices {
            installed[index].isBuiltin = true
        }
        installed.append(contentsOf: overrides.custom)
        // Overrides apply to builtins AND customs alike: a custom
        // plugin's enabled/config live here, not in its stored record
        // (setEnabled/setConfig only write the override maps).
        for index in installed.indices {
            let id = installed[index].id
            installed[index].enabled = overrides.enabled[id] ?? installed[index].enabled
            if let config = overrides.config[id] {
                installed[index].config = config
            }
        }
        plugins = installed
        refreshConnectionStatus()
    }

    private func persist() {
        guard let data = try? JSONEncoder().encode(overrides) else { return }
        UserDefaults.standard.set(data, forKey: Self.overridesKey)
    }

    // MARK: - Connection status (local derivation, no network)

    /// Derives connected/reason from what is actually configured:
    /// api_key plugins need a key (Keychain, via `hasKey`), url_scheme
    /// plugins (Obsidian) need a vault name, anything else needs nothing.
    /// Called after every state change so a card never shows stale status.
    func refreshConnectionStatus() {
        for index in plugins.indices {
            let plugin = plugins[index]
            if plugin.auth == "api_key" || plugin.requiresKey {
                if plugin.hasKey {
                    plugins[index].connected = true
                    plugins[index].connectionStatus = "connected"
                    plugins[index].statusReason = "已连接"
                } else {
                    plugins[index].connected = false
                    plugins[index].connectionStatus = "not_connected"
                    plugins[index].statusReason = "未连接：未配置 API Key，请在下方粘贴你的 Key（Key 只存钥匙串，不会回显）"
                }
            } else if plugin.auth == "url_scheme" {
                let vault = plugin.config["vault"]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                if vault.isEmpty {
                    plugins[index].connected = false
                    plugins[index].connectionStatus = "not_connected"
                    plugins[index].statusReason = "未连接：未配置 Obsidian vault，请在下方填写 vault 名称"
                } else {
                    plugins[index].connected = true
                    plugins[index].connectionStatus = "connected"
                    plugins[index].statusReason = "已连接：vault 为 \(vault)"
                }
            } else {
                plugins[index].connected = true
                plugins[index].connectionStatus = "connected"
                plugins[index].statusReason = "已连接：无需凭证"
            }
        }
    }

    /// Called by the view after it checks the Keychain: `hasKey` is true
    /// when a key is stored for that plugin id. The value itself never
    /// enters this type.
    func refreshKeyPresence(_ hasKeyForID: (String) -> Bool) {
        for index in plugins.indices {
            plugins[index].hasKey = hasKeyForID(plugins[index].id)
        }
        refreshConnectionStatus()
    }

    // MARK: - CRUD

    var availableBuiltins: [Plugin] {
        let installed = Set(plugins.map(\.id))
        return Self.loadCatalogue().plugins.filter { !installed.contains($0.id) }
    }

    func installBuiltin(id: String) {
        guard let entry = Self.loadCatalogue().plugins.first(where: { $0.id == id }),
              !plugins.contains(where: { $0.id == id }) else { return }
        overrides.removedBuiltinIDs.removeAll { $0 == id }
        var plugin = entry
        plugin.isBuiltin = true
        plugins.append(plugin)
        persist()
        refreshConnectionStatus()
    }

    /// Custom plugin: name + type + entry address only. `id` is a slug of
    /// the name (or `custom-<random>` when the name has no ASCII letters,
    /// e.g. a Chinese name). Returns nil when the name is already used.
    @discardableResult
    func addCustom(name: String, type: String, entryURL: String, description: String = "") -> Plugin? {
        let cleanName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanName.isEmpty,
              !type.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !entryURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !plugins.contains(where: { $0.name.caseInsensitiveCompare(cleanName) == .orderedSame }) else {
            return nil
        }
        let slug = cleanName.lowercased().unicodeScalars
            .map { CharacterSet.alphanumerics.contains($0) ? String($0) : "-" }
            .joined()
            .split(separator: "-").joined(separator: "-")
        let id = slug.isEmpty ? "custom-\(UUID().uuidString.prefix(8).lowercased())" : slug
        let plugin = Plugin(id: id, name: cleanName, description: description,
                            pluginType: type, capabilities: [], auth: "api_key",
                            entryURL: entryURL, requiresKey: true, keyEnvVar: nil,
                            configKeys: [], enabled: false, isBuiltin: false)
        overrides.custom.append(plugin)
        plugins.append(plugin)
        persist()
        refreshConnectionStatus()
        return plugin
    }

    func remove(id: String) {
        guard let plugin = plugins.first(where: { $0.id == id }) else { return }
        plugins.removeAll { $0.id == id }
        overrides.custom.removeAll { $0.id == id }
        if plugin.isBuiltin { overrides.removedBuiltinIDs.append(id) }
        overrides.enabled.removeValue(forKey: id)
        overrides.config.removeValue(forKey: id)
        persist()
    }

    func setEnabled(id: String, enabled: Bool) {
        guard let index = plugins.firstIndex(where: { $0.id == id }) else { return }
        plugins[index].enabled = enabled
        overrides.enabled[id] = enabled
        persist()
    }

    /// Forget the stored key for one plugin (disconnect). The plugin stays
    /// installed; its status flips to 未连接. The Keychain delete itself
    /// is done by the view — this only clears the in-memory flag.
    func disconnect(id: String) {
        guard let index = plugins.firstIndex(where: { $0.id == id }) else { return }
        plugins[index].hasKey = false
        refreshConnectionStatus()
    }

    func setConfig(id: String, key: String, value: String) {
        guard let index = plugins.firstIndex(where: { $0.id == id }) else { return }
        let clean = value.trimmingCharacters(in: .whitespacesAndNewlines)
        if clean.isEmpty {
            plugins[index].config.removeValue(forKey: key)
            overrides.config[id]?.removeValue(forKey: key)
        } else {
            plugins[index].config[key] = clean
            overrides.config[id, default: [:]][key] = clean
        }
        persist()
        refreshConnectionStatus()
    }

    // MARK: - Obsidian export (pure URL building, no network)

    /// obsidian://new URL that creates the note in the configured vault.
    /// Nil when no vault is configured — the caller shows the reason
    /// from `statusReason` instead of opening a broken URL.
    func obsidianExportURL(title: String, body: String) -> URL? {
        guard let obsidian = plugins.first(where: { $0.id == "obsidian" }),
              obsidian.connected,
              let vault = obsidian.config["vault"], !body.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return nil
        }
        let cleanTitle = title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? "ScholarFeed 笔记" : title.trimmingCharacters(in: .whitespacesAndNewlines)
        var components = URLComponents()
        components.scheme = "obsidian"
        components.host = "new"
        components.queryItems = [
            URLQueryItem(name: "vault", value: vault),
            URLQueryItem(name: "file", value: "ScholarFeed/\(cleanTitle).md"),
            URLQueryItem(name: "content", value: body),
        ]
        return components.url
    }

    // MARK: - Backend sync (best-effort; local state is the fallback)

    /// Merge a backend list into the local list without ever deleting.
    /// The backend may only update state for plugins that are still
    /// installed here (enabled / connected) and add rows this device has
    /// never seen; it may never remove a local plugin, resurrect one the
    /// user deleted here, or replace the list with an empty one. Local
    /// custom plugins always stay, even when the backend never saw them.
    /// Key presence is local (Keychain) unless the backend itself holds
    /// a key: keep whichever side says yes. `connected` is then
    /// re-derived from what this device can actually do (see
    /// refreshConnectionStatus), so a card never claims a connection
    /// this device does not have.
    func mergeBackendPlugins(_ backend: [Plugin]) {
        guard !backend.isEmpty else {
            lastError = "后端插件列表为空，未替换本地列表。"
            return
        }
        let localKeys = Dictionary(uniqueKeysWithValues: plugins.map { ($0.id, $0.hasKey) })
        var merged = plugins
        for incoming in backend {
            // The user deleted this one on this device: a backend that
            // still lists it (e.g. the DELETE push failed) must not
            // bring it back.
            if overrides.removedBuiltinIDs.contains(incoming.id) { continue }
            if let index = merged.firstIndex(where: { $0.id == incoming.id }) {
                merged[index].enabled = incoming.enabled
                merged[index].connected = incoming.connected
                merged[index].connectionStatus = incoming.connectionStatus
                merged[index].statusReason = incoming.statusReason
                merged[index].hasKey = localKeys[incoming.id] ?? incoming.hasKey
            } else {
                var plugin = incoming
                plugin.hasKey = localKeys[plugin.id] ?? plugin.hasKey
                merged.append(plugin)
            }
        }
        plugins = merged
        refreshConnectionStatus()
        lastError = nil
    }

    /// Pull the installed list from the backend when one is configured.
    /// On any failure the local list stays untouched and `lastError`
    /// explains it in Chinese. No-op when `baseURL` is empty.
    /// @MainActor: this type is a non-Sendable @Observable class and all
    /// callers are MainActor view code — awaiting a nonisolated async
    /// method on it from the main actor would hand a non-Sendable
    /// receiver to another isolation domain, which Swift 6 complete
    /// concurrency may reject. The method only touches this registry
    /// and URLSession, so MainActor isolation costs nothing.
    @MainActor
    func refreshFromBackend(baseURL: String) async {
        let base = baseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !base.isEmpty, let root = URL(string: base) else {
            // 空地址也不是静默 return：写 lastError，让插件页说清原因。
            lastError = "后端地址无效，请在设置里检查。"
            return
        }
        let url = root.appendingPathComponent("/api/v1/plugins/")
        do {
            var request = URLRequest(url: url)
            request.timeoutInterval = 30
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                lastError = "后端插件列表拉取失败：HTTP \((response as? HTTPURLResponse)?.statusCode ?? 0)。"
                return
            }
            struct ListResponse: Decodable { var plugins: [Plugin] }
            let decoded = try JSONDecoder().decode(ListResponse.self, from: data)
            mergeBackendPlugins(decoded.plugins)
        } catch {
            lastError = "后端插件列表拉取失败：\(error.userFacingMessage)。"
        }
    }

    /// Push one state change to the backend (best-effort): enable /
    /// disable / delete / install. Failures only set `lastError`; the
    /// local change already applied stays. @MainActor for the same
    /// reason as `refreshFromBackend` (non-Sendable receiver awaited
    /// from MainActor view code).
    @MainActor
    func pushToBackend(baseURL: String, path: String, method: String, body: Data? = nil) async {
        let base = baseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !base.isEmpty, let root = URL(string: base) else {
            lastError = "后端地址无效，请在设置里检查。"
            return
        }
        var request = URLRequest(url: root.appendingPathComponent(path))
        request.httpMethod = method
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        do {
            let (_, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                lastError = "后端同步失败：HTTP \((response as? HTTPURLResponse)?.statusCode ?? 0)。"
                return
            }
            lastError = nil
        } catch {
            lastError = "后端同步失败：\(error.userFacingMessage)。"
        }
    }
}
