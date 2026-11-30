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
                        if AIConfigStore.deleteAPIKey() {
                            keyMessage = "Key 已清除。"
                        } else {
                            keyMessage = "无已保存的 Key。"
                        }
                    }
                    .disabled(!hasAPIKey)
                }
                if let keyMessage { Text(keyMessage).font(.caption).foregroundStyle(.secondary) }
                LabeledContent("Base URL", value: storedBaseURL.isEmpty ? "未配" : "已配")
                LabeledContent("模型名", value: storedModel.isEmpty ? "未配" : "已配")
                LabeledContent("API Key", value: hasAPIKey ? "已配（存于钥匙串）" : "未配")
                LabeledContent("通用 API 模型", value: isAPIConfigured ? "可用" : "未配齐")
                Text("不写死任何一家模型：Base URL 指向任意 OpenAI 兼容端点即可，Key 只存本机钥匙串，不上传、不进代码。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Section("引擎") {
                Toggle("设备端（Apple Intelligence）", isOn: $storedOnDeviceEnabled)
                Toggle("通用 API 模型", isOn: $storedAPIEnabled)
                Picker("默认引擎", selection: Binding(
                    get: { storedDefaultEngineRaw },
                    set: { storedDefaultEngineRaw = $0 }
                )) {
                    ForEach(AIEngine.allCases, id: \.self) { engine in
                        Text(engine.displayName).tag(engine.rawValue)
                    }
                }
                Text("设备端：\(AIEngine.onDevice.capabilityNote)通用 API 模型：\(AIEngine.api.capabilityNote)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if !storedOnDeviceEnabled && !storedAPIEnabled {
                    Text("两条引擎都已关闭：Reader 将只显示抽取式摘要，不调用任何模型。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Section("说明") {
                Text("解读只在 Reader 里点“AI 解读”时手动触发，不自动跑、不后台跑。结果按论文与引擎缓存，重复点开不重复调用、不重复花钱；换引擎或点“重新解读”才会再次调用。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text("设备未配 Key 但配了后端时，通用 API 模型走后端 /ai/interpret（后端用自己的环境变量 Key）；设备端不需要 Key。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle("AI 解读")
        .navigationBarTitleDisplayMode(.inline)
    }
}
