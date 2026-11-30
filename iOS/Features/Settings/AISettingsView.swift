import SwiftUI

/// AI 解读设置（2026-11-30，A 组）。
///
/// 单独成页，不改 SettingsView / AppState / Store（别的组也在动，
/// 由协调人统一合并——插入代码见 `Documentation/ai.md`）。
///
/// 可配三项，与后端同一字段名（baseURL / apiKey / model）：
/// - base URL、模型名 → UserDefaults（@AppStorage），不是秘密；
/// - API Key → 只存 Keychain（`KeychainHelper`，service
///   "scholarfeed-ai-api-key"），绝不进 UserDefaults / SwiftData / 代码；
///   本页只显示“已配 / 未配”，从不回显 Key 本身。
///
/// 两条引擎都能选、都能关；默认引擎在设置里选其一，Reader 里点
/// “AI 解读”时也可临时换。解读只手动触发，不自动、不后台跑；
/// 结果按论文 id + 引擎缓存，重复点开不重复调用、不重复花钱。
struct AISettingsView: View {
    @AppStorage(AIConfigStore.baseURLKey) private var storedBaseURL = AIConfig.default.baseURL
    @AppStorage(AIConfigStore.modelKey) private var storedModel = ""
    @AppStorage(AIConfigStore.onDeviceEnabledKey) private var storedOnDeviceEnabled = true
    @AppStorage(AIConfigStore.apiEnabledKey) private var storedAPIEnabled = true
    @AppStorage(AIConfigStore.defaultEngineKey) private var storedDefaultEngineRaw = AIEngine.onDevice.rawValue

    @State private var apiKeyInput = ""
    @State private var keyMessage: String?
    @State private var isConfirmingClearKey = false
    // 设备端可用性快照（2026-11-30 细节轮）：打开设置页时读一次，
    // 从系统设置回来（scenePhase 回到 .active）时重读。
    @State private var onDeviceStatus = OnDeviceAvailability(isAvailable: false, reason: nil)
    @Environment(\.scenePhase) private var scenePhase

    private var defaultEngine: AIEngine {
        AIEngine(rawValue: storedDefaultEngineRaw) ?? .onDevice
    }

    private var hasAPIKey: Bool { AIConfigStore.hasAPIKey }

    private var isAPIConfigured: Bool {
        hasAPIKey
            && !storedModel.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && !storedBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        Form {
            Section("通用 API 模型（OpenAI 兼容）") {
                TextField("Base URL，如 https://api.openai.com/v1", text: $storedBaseURL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                TextField("模型名，如各家兼容端点提供的模型名", text: $storedModel)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                SecureField("API Key（存入钥匙串，不显示）", text: $apiKeyInput)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                HStack {
                    Button("保存 Key 到钥匙串") {
                        if apiKeyInput.isEmpty {
                            keyMessage = "Key 为空，未保存。"
                        } else if AIConfigStore.saveAPIKey(apiKeyInput) {
                            apiKeyInput = ""
                            keyMessage = "已保存到钥匙串。"
                        } else {
                            keyMessage = "保存失败，请重试。"
                        }
                    }
                    Spacer()
                    Button("清除 Key", role: .destructive) {
                        isConfirmingClearKey = true
                    }
                    .disabled(!hasAPIKey)
                }
                if let keyMessage { Text(keyMessage).font(.caption).foregroundStyle(.secondary) }
                LabeledContent("Base URL", value: storedBaseURL.isEmpty ? "未配" : "已配")
                LabeledContent("模型名", value: storedModel.isEmpty ? "未配" : "已配")
                LabeledContent("API Key", value: hasAPIKey ? "已配（存于钥匙串）" : "未配")
                LabeledContent("通用 API 模型", value: isAPIConfigured ? "可用" : "未配齐")
            }
            Section("引擎") {
                Toggle("设备端（Apple Intelligence）", isOn: $storedOnDeviceEnabled)
                // 设备端状态行（2026-11-30 细节轮）：可用 / 不可用 + 具体原因 + 该怎么办，
                // 不只留一个开关。原因文案与 interpretOnDevice / Reader 报错共用同一份。
                // “重新检查”按钮（细节轮追加）：点一下当场重读 availability——
                // 模型刚下好、刚在系统设置里打开开关时，不用退出重进本页。
                HStack(alignment: .top) {
                    Text("设备端状态：\(onDeviceStatus.statusLine)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("重新检查") {
                        Task { await recheckOnDeviceStatus() }
                    }
                    .font(.caption)
                }
                Toggle("通用 API 模型", isOn: $storedAPIEnabled)
                Picker("默认引擎", selection: Binding(
                    get: { storedDefaultEngineRaw },
                    set: { storedDefaultEngineRaw = $0 }
                )) {
                    ForEach(AIEngine.allCases, id: \.self) { engine in
                        Text(engine.displayName).tag(engine.rawValue)
                    }
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text("设备端：\(AIEngine.onDevice.capabilityNote)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text("通用 API 模型：\(AIEngine.api.capabilityNote)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if !storedOnDeviceEnabled && !storedAPIEnabled {
                    Text("两条引擎都已关闭：Reader 将只显示抽取式摘要，不调用任何模型。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Section("说明") {
                Text("解读只手动触发，结果按论文与引擎缓存，不重复调用。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("AI 解读")
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("清除 API Key？", isPresented: $isConfirmingClearKey) {
            Button("清除", role: .destructive) {
                if AIConfigStore.deleteAPIKey() {
                    keyMessage = "Key 已清除。"
                } else {
                    keyMessage = "无已保存的 Key。"
                }
            }
            Button("取消", role: .cancel) {}
        } message: {
            Text("清除后需重新粘贴 Key 才能使用通用 API 模型。")
        }
        .task { await refreshOnDeviceStatus() }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .active {
                Task { await refreshOnDeviceStatus() }
            }
        }
    }

    /// 重读设备端可用性（打开设置页时一次，从系统设置回来时再读一次）。
    private func refreshOnDeviceStatus() async {
        // `OnDeviceAvailability.current()` 是同步的 @MainActor 方法，调用方
        // 也在主线程隔离里，不需要 `await`（Xcode 报“await 后无异步操作”）。
        onDeviceStatus = OnDeviceAvailability.current()
    }

    /// “重新检查”按钮：先回到“正在检查…”再当场重读 availability，
    /// 让用户看到这次是刚读的，不是进页时那次的旧快照。
    private func recheckOnDeviceStatus() async {
        onDeviceStatus = OnDeviceAvailability(isAvailable: false, reason: nil)
        await refreshOnDeviceStatus()
    }
}
