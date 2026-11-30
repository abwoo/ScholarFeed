import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

// MARK: - 设备端可用性原因（2026-11-30 细节轮）
//
// 根因：`interpretOnDevice` 以前只查 `SystemLanguageModel.default.isAvailable`
// 一个布尔值，不可用时只给一句笼统的话，用户分不清是设备不支持、
// 没打开开关，还是模型没下好。这里按 FoundationModels 的
// `SystemLanguageModel.Availability` 三种原因分别给中文原因与下一步
// （以 Apple 官方文档“Detecting available Apple Foundation Models”核实：
// `.available` / `.unavailable(.deviceNotEligible)` /
// `.unavailable(.appleIntelligenceNotEnabled)` / `.unavailable(.modelNotReady)`；
// 未来新增原因走 `@unknown default` → `.unknown`）。
//
// App 侧根因复核（2026-11-30 细节轮追加，未找到 App 侧根因）：
// 用户真机 iPhone Air（A19 Pro，出厂 iOS 26）上报的旧报错是
// “设备端模型不可用：系统模型当前不可用（可能尚未下载或设备不支持）……”——
// 前缀“设备端模型不可用：”是 `AIClientError.onDeviceUnavailable` 的
// errorDescription，`#else`（canImport 失败）分支的文案是另一句
// “当前系统不支持 Apple Intelligence 设备端模型……”，所以该报错
// 证明真机编进的是 `#if canImport(FoundationModels)` 真分支、
// 且已走到 `SystemLanguageModel` 的可用性判断，不是框架没链上。
// 其余四项也逐项核过：pbxproj 里没有任何 PBXFrameworksBuildPhase，
// 系统框架靠 Swift `import` 自动链接（Xcode 默认），且 App 已在真机上
// 跑到 `SystemLanguageModel.default.availability`——链不上会在启动时
// dyld 失败，根本到不了这一步；部署目标 iOS 26.0（project.yml 与
// pbxproj 一致）、SDK 为 Xcode 26 的 iphoneos、Swift 6.0；
// 可用性检查用同步的 `MainActor.run`，建会话与调模型用
// `Task { @MainActor in }`（见 AIClient.swift 的 interpretOnDevice，
// 2026-11-30 编译修复：异步闭包不能包进 MainActor.run）；
// 顺序是先查 availability 再建 `LanguageModelSession`；原生 App 用
// Foundation Models 不需要额外的 entitlement 与 Info.plist 键
// （Apple 官方文档未列出；网上流传的 entitlement / plist 键是
// Titanium 等第三方壳的打包要求，不适用于原生 Swift App）。
// 结论：App 侧无根因。机型、开关、模型下载、系统功能可用四项用户侧
// 也已基本排除，剩余只能是系统侧“模型没交给第三方 App 用”的状态
// 或 iOS 26 初版问题——等用户在真机上看设置页状态行定性：
// 若状态行报 `.modelNotReady`，就是系统侧模型未就绪；
// 若报 `.appleIntelligenceNotEnabled`，则是第三方 App 视角下的开关状态。
// 本文件不为此加任何绕过逻辑：availability 说不可用就不可用，
// 只给诊断与兜底，不猜、不重试、不偷换引擎。
//
// 单独成文件的原因：测试 target 把 `AIClient.swift` 排除在外
// （见 `iOS/project.yml`，AIClient 依赖 KeychainHelper），
// 而本文件只有 Foundation 依赖，App / 测试 / 扩展三个 target 都能编；
// 回归测试 mock 枚举值即可覆盖文案映射，不做真实模型调用。
enum OnDeviceUnavailableReason: String, Sendable {
    case deviceNotEligible
    case appleIntelligenceNotEnabled
    case modelNotReady
    /// 未来 SDK 新增的原因时的兜底。
    case unknown
    /// 编译目标没有 FoundationModels（当前系统不支持设备端模型）。
    case systemNotSupported

    /// 完整中文原因 + 下一步。Reader 报错与 `interpretOnDevice` 共用同一份文案。
    var message: String {
        switch self {
        case .deviceNotEligible:
            return "设备不支持 Apple Intelligence：需要 iPhone 15 Pro 及更新机型，或搭载 M 芯片的 iPad。换一台支持的设备才能用设备端解读，也可以改用通用 API 模型。"
        case .appleIntelligenceNotEnabled:
            return "Apple Intelligence 未打开：请去“设置 → Apple Intelligence 与 Siri”里打开，并确认设备语言与 Siri 语言已设为受支持的语言。打开后回到本 App 再试。"
        case .modelNotReady:
            return "设备端模型还没下载好：请连接 Wi-Fi、接上电源，等一会儿再试，不用反复点。模型下好后会自动可用。"
        case .unknown:
            return "设备端模型当前不可用，请稍后再试，或在设置里改用通用 API 模型。"
        case .systemNotSupported:
            return "当前系统不支持 Apple Intelligence 设备端模型，请改用通用 API 模型。"
        }
    }
}

/// 设备端可用性快照（设置页引擎区状态行用）。
struct OnDeviceAvailability: Sendable {
    var isAvailable: Bool
    /// 可用时为 nil；还没读到时也为 nil（状态行显示“正在检查…”）。
    var reason: OnDeviceUnavailableReason?

    /// 设置页状态行：可用 / 不可用 + 具体原因 + 该怎么办。
    var statusLine: String {
        if isAvailable { return "可用" }
        guard let reason else { return "正在检查…" }
        return "不可用：" + reason.message
    }

#if canImport(FoundationModels)
    /// 当前可用性。`SystemLanguageModel` 可能是 MainActor 隔离的，
    /// 这里标 @MainActor，调用方在 MainActor 上读（见设置页）。
    @MainActor static func current() -> OnDeviceAvailability {
        if let reason = unavailableReason(from: SystemLanguageModel.default.availability) {
            return OnDeviceAvailability(isAvailable: false, reason: reason)
        }
        return OnDeviceAvailability(isAvailable: true, reason: nil)
    }

    /// SDK 的 availability → 与 SDK 无关的原因枚举；可用时返回 nil。
    @MainActor static func unavailableReason(
        from availability: SystemLanguageModel.Availability
    ) -> OnDeviceUnavailableReason? {
        switch availability {
        case .available:
            return nil
        case .unavailable(.deviceNotEligible):
            return .deviceNotEligible
        case .unavailable(.appleIntelligenceNotEnabled):
            return .appleIntelligenceNotEnabled
        case .unavailable(.modelNotReady):
            return .modelNotReady
        @unknown default:
            return .unknown
        }
    }
#else
    @MainActor static func current() -> OnDeviceAvailability {
        OnDeviceAvailability(isAvailable: false, reason: .systemNotSupported)
    }
#endif
}

// MARK: - 设备端失败后的兜底决策（2026-11-30 细节轮追加）
//
// 纯逻辑：只看三个布尔输入，不读 Keychain、不读 UserDefaults、不调模型，
// 所以回归测试可直接断言两种按钮状态。
// - API 引擎在设置里被关掉时不给兜底（nil）：那是用户主动关的，不替他开，
//   Reader 里原有的“重试”（引擎选择器）仍在。
// - 开着，且直连配齐（Key + 模型名 + Base URL）或后端已配（API 引擎可走
//   后端 Key）时，一键用 API 引擎跑本次解读——只在用户点下按钮的那一下
//   才换引擎，绝不自动切换、也不改默认引擎。
// - 开着但两边都没配齐时，按钮进 AI 设置页配 Key / 模型名。
enum OnDeviceFallback {
    enum Action: Equatable {
        /// 点一下直接用 API 引擎跑本次解读。
        case runAPI
        /// 去 AI 设置页配通用 API 模型。
        case configureAPI
    }

    static func action(apiEnabled: Bool, apiConfigured: Bool, backendConfigured: Bool) -> Action? {
        guard apiEnabled else { return nil }
        return (apiConfigured || backendConfigured) ? .runAPI : .configureAPI
    }

    static func buttonTitle(for action: Action) -> String {
        switch action {
        case .runAPI: return "改用通用 API 模型解读"
        case .configureAPI: return "去设置里配通用 API 模型"
        }
    }
}
