import Foundation

/// AI 解读的配置模型（2026-11-30，A 组）。
///
/// 与后端同一字段名：baseURL / apiKey / model（见
/// `Backend/api/config.py` 的 AIConfig 与 `Documentation/ai.md`）。
/// 三项均可配，不写死任何一家模型：baseURL 指向任意 OpenAI 兼容端点。
///
/// 存储规则（硬性）：
/// - baseURL、model、引擎开关、默认引擎 → UserDefaults（@AppStorage），
///   这些都不是秘密。
/// - apiKey 只存 Keychain（`KeychainHelper`，service
///   "scholarfeed-ai-api-key"），绝不存 UserDefaults / SwiftData / 代码。
///   本 struct 根本不持有 apiKey 字段，拿不到就写不进去。
enum AIEngine: String, Codable, CaseIterable, Sendable {
    case onDevice = "onDevice"   // 设备端 Apple Intelligence（Foundation Models）
    case api = "api"             // 通用 API 模型（OpenAI 兼容端点）

    var displayName: String {
        switch self {
        case .onDevice: return "设备端（Apple Intelligence）"
        case .api: return "通用 API 模型"
        }
    }

    /// 设备端能力有限：只做短摘要与关键点，不做方法解读。
    var capabilityNote: String {
        switch self {
        case .onDevice: return "仅做短摘要与关键点，不做方法解读。"
        case .api: return "结构化解读：研究问题、逻辑链、方法、验证、局限、可借鉴点。"
        }
    }
}

/// 非秘密的 AI 配置（baseURL / model / 引擎开关 / 默认引擎）。
/// apiKey 不在这里，见 AIConfigStore。
struct AIConfig: Codable, Equatable, Sendable {
    var baseURL: String
    var model: String
    var onDeviceEnabled: Bool
    var apiEnabled: Bool
    var defaultEngine: AIEngine

    static let `default` = AIConfig(
        baseURL: "https://api.openai.com/v1",
        model: "",
        onDeviceEnabled: true,
        apiEnabled: true,
        defaultEngine: .onDevice
    )

    /// 通用 API 模型是否配齐（三项缺一不可；缺 Key 即未配置）。
    var isAPIConfigured: Bool {
        AIConfigStore.hasAPIKey
            && !model.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && !baseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// 至少有一条引擎可用（设备端可用与否还要看系统模型状态，见 AIClient）。
    var enabledEngines: [AIEngine] {
        var engines: [AIEngine] = []
        if onDeviceEnabled { engines.append(.onDevice) }
        if apiEnabled { engines.append(.api) }
        return engines
    }
}

/// AI 配置的读写：UserDefaults 存非秘密项，Keychain 只存 Key。
/// 与 AISettingsView 用同一批 @AppStorage 键，两边是同一份配置。
enum AIConfigStore {
    static let baseURLKey = "scholarfeed.ai.baseURL"
    static let modelKey = "scholarfeed.ai.model"
    static let onDeviceEnabledKey = "scholarfeed.ai.onDeviceEnabled"
    static let apiEnabledKey = "scholarfeed.ai.apiEnabled"
    static let defaultEngineKey = "scholarfeed.ai.defaultEngine"

    /// Keychain service 名（与后端 Bearer token 的 service 不同）。
    static let apiKeyService = "scholarfeed-ai-api-key"

    static func load() -> AIConfig {
        let defaults = UserDefaults.standard
        let rawEngine = defaults.string(forKey: defaultEngineKey)
        return AIConfig(
            baseURL: defaults.string(forKey: baseURLKey) ?? AIConfig.default.baseURL,
            model: defaults.string(forKey: modelKey) ?? "",
            onDeviceEnabled: defaults.object(forKey: onDeviceEnabledKey) as? Bool ?? true,
            apiEnabled: defaults.object(forKey: apiEnabledKey) as? Bool ?? true,
            defaultEngine: AIEngine(rawValue: rawEngine ?? "") ?? .onDevice
        )
    }

    static func save(_ config: AIConfig) {
        let defaults = UserDefaults.standard
        defaults.set(config.baseURL, forKey: baseURLKey)
        defaults.set(config.model, forKey: modelKey)
        defaults.set(config.onDeviceEnabled, forKey: onDeviceEnabledKey)
        defaults.set(config.apiEnabled, forKey: apiEnabledKey)
        defaults.set(config.defaultEngine.rawValue, forKey: defaultEngineKey)
    }

    // MARK: - API Key（只走 Keychain）

    static var hasAPIKey: Bool {
        guard let key = KeychainHelper.shared.read(service: apiKeyService) else { return false }
        return !key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    static func readAPIKey() -> String? {
        KeychainHelper.shared.read(service: apiKeyService)
    }

    @discardableResult
    static func saveAPIKey(_ key: String) -> Bool {
        KeychainHelper.shared.save(key, service: apiKeyService)
    }

    @discardableResult
    static func deleteAPIKey() -> Bool {
        KeychainHelper.shared.delete(service: apiKeyService)
    }
}
