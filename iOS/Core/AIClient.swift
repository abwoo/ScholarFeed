import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

/// 通用 AI 解读客户端（2026-11-30，A 组）。
///
/// 双轨分工：
/// - 设备端（Apple Intelligence / Foundation Models）：iOS 26 + 系统模型
///   可用时才跑，只做短摘要与关键点，不做深讲；不可用时明确提示，不静默降级。
/// - 通用 API 模型：OpenAI 兼容 `/chat/completions`，baseURL / apiKey /
///   model 均可配，不写死任何一家模型。优先用设备钥匙串里的 Key 直连
///   用户自己的端点；设备未配 Key 但配了后端时，走后端 `/ai/interpret`
///  （后端用自己的环境变量 Key），同样不编造内容。
///
/// 手动触发：本客户端没有任何自动调用；只有 Reader 的“AI 解读”按钮
/// 点下后才跑。结果由 AIInterpretationCache 按论文 id + 引擎缓存，
/// 重复点开不重复调用、不重复花钱。
///
/// 诚实规则与后端一致（见 `Backend/intelligence/ai_client.py`）：
/// 每条带原文依据 quote（逐字出现才保留），没拿到全文时方法解读与
/// 验证方法写“未核实”，不编内容；失败一律给中文原因。
struct AIInterpretationField: Codable, Hashable, Sendable {
    var text: String
    var quotes: [String]

    static let notVerified = AIInterpretationField(text: "未核实", quotes: [])
}

struct AIInterpretation: Codable, Hashable, Sendable {
    var paperID: String
    var basis: String            // "abstract" | "full_text"
    var engine: AIEngine
    var model: String            // 设备端为 "on-device"，API 为模型名
    var researchQuestion: AIInterpretationField
    var logicChain: AIInterpretationField
    var methodDeepDive: AIInterpretationField
    var validationMethods: AIInterpretationField
    var limitations: AIInterpretationField
    var reusablePoints: AIInterpretationField

    enum CodingKeys: String, CodingKey {
        case paperID = "paper_id"
        case basis, engine, model
        case researchQuestion = "research_question"
        case logicChain = "logic_chain"
        case methodDeepDive = "method_deep_dive"
        case validationMethods = "validation_methods"
        case limitations
        case reusablePoints = "reusable_points"
    }

    /// 设备端短摘要：只有研究问题（短摘要）与可借鉴点（关键点）有内容，
    /// 其余深讲字段一律“未核实（设备端仅做短摘要，不做深讲）”。
    static func onDeviceSummary(paperID: String, summary: String, keyPoints: [String]) -> AIInterpretation {
        let deepDiveUnavailable = AIInterpretationField(
            text: "未核实（设备端模型仅做短摘要，不做深讲）", quotes: [])
        return AIInterpretation(
            paperID: paperID, basis: "abstract", engine: .onDevice, model: "on-device",
            researchQuestion: AIInterpretationField(text: summary, quotes: []),
            logicChain: deepDiveUnavailable,
            methodDeepDive: deepDiveUnavailable,
            validationMethods: deepDiveUnavailable,
            limitations: deepDiveUnavailable,
            reusablePoints: AIInterpretationField(
                text: keyPoints.isEmpty ? "未核实" : keyPoints.joined(separator: "\n"),
                quotes: []))
    }
}

/// 解读结果缓存：按论文 id + 引擎，存在 UserDefaults（JSON 编码）。
/// 缓存里只有解读文本，不含任何 Key。重复点开同一篇直接读缓存，
/// 不发请求、不花钱；换引擎则重新解读（不同引擎的结果分开缓存）。
enum AIInterpretationCache {
    private static func key(paperID: String, engine: AIEngine) -> String {
        "scholarfeed.aiInterpretation.\(paperID).\(engine.rawValue)"
    }

    static func load(paperID: String, engine: AIEngine) -> AIInterpretation? {
        guard let data = UserDefaults.standard.data(forKey: key(paperID: paperID, engine: engine)) else {
            return nil
        }
        return try? JSONDecoder().decode(AIInterpretation.self, from: data)
    }

    static func save(_ interpretation: AIInterpretation) {
        guard let data = try? JSONEncoder().encode(interpretation) else { return }
        UserDefaults.standard.set(data, forKey: key(paperID: interpretation.paperID, engine: interpretation.engine))
    }

    static func clear(paperID: String, engine: AIEngine) {
        UserDefaults.standard.removeObject(forKey: key(paperID: paperID, engine: engine))
    }

    static func clearAll(paperID: String) {
        for engine in AIEngine.allCases { clear(paperID: paperID, engine: engine) }
    }
}

enum AIClientError: Error, LocalizedError {
    case notConfigured(String)
    case unauthorized
    case rateLimited
    case timeout
    case backendUnavailable(String)
    case onDeviceUnavailable(String)
    case invalidResponse

    /// 句末补“。”：detail 自身可能已带句号（如“…模型。”），直接拼接会出“。。”，
    /// 已带“。”/“！”/“？”时不再补。
    private static func endingWithPeriod(_ detail: String) -> String {
        detail.hasSuffix("。") || detail.hasSuffix("！") || detail.hasSuffix("？") ? detail : detail + "。"
    }

    var errorDescription: String? {
        switch self {
        case .notConfigured(let detail):
            return "AI 未配置：\(Self.endingWithPeriod(detail))"
        case .unauthorized:
            return "AI Key 无效或已过期（401）。请在设置 → AI 解读里检查 Key 是否正确、是否已过期。"
        case .rateLimited:
            return "AI 请求过于频繁（429，触发限流）。请稍等片刻再试。"
        case .timeout:
            return "AI 请求超时，请检查网络后重试。"
        case .backendUnavailable(let detail):
            return "后端 AI 接口不可用：\(Self.endingWithPeriod(detail))"
        case .onDeviceUnavailable(let detail):
            return "设备端模型不可用：\(Self.endingWithPeriod(detail))"
        case .invalidResponse:
            return "AI 服务返回了无法解析的内容，已丢弃，未编造解读。"
        }
    }
}

struct AIClient: Sendable {
    private let session: URLSession

    init(session: URLSession = .shared) {
        self.session = session
    }

    // MARK: - 入口（手动触发专用）

    /// 按引擎解读一篇论文。调用方（Reader）负责先查缓存：缓存命中时
    /// 不要调这里。`fullText` 只有拿到开放获取全文时才传，否则传 nil，
    /// 此时方法与验证字段返回“未核实”。
    func interpret(paper: Paper, fullText: String? = nil, engine: AIEngine,
                   backendBaseURL: String = "") async throws -> AIInterpretation {
        switch engine {
        case .onDevice:
            return try await interpretOnDevice(paper: paper)
        case .api:
            let config = AIConfigStore.load()
            if config.isAPIConfigured, let key = AIConfigStore.readAPIKey() {
                return try await interpretViaProvider(paper: paper, fullText: fullText,
                                                      config: config, apiKey: key)
            }
            if !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return try await interpretViaBackend(paper: paper, backendBaseURL: backendBaseURL)
            }
            throw AIClientError.notConfigured(
                "通用 API 模型缺少 Key 或模型名。请在设置 → AI 解读里配置，"
                + "或配置后端地址走后端 Key。")
        }
    }

    // MARK: - 设备端（Apple Intelligence，短摘要 only）

    func interpretOnDevice(paper: Paper) async throws -> AIInterpretation {
#if canImport(FoundationModels)
        let prompt = """
        只根据下面这篇论文的标题与摘要，用中文写一段 2–3 句的短摘要，\
        再列出最多 3 个关键点。不要展开方法解读，不要编造摘要里没有的内容。\
        没有把握的部分写“未核实”。
        标题：\(paper.title)
        摘要：\(paper.abstract ?? "（无摘要）")
        先写短摘要，空一行，再写“关键点：”然后每行一个关键点。
        """
        do {
            // 可用性检查是同步的：只把这一步放进 MainActor.run（同步闭包，
            // `unavailableReason` 本身就是 @MainActor）。异步的建会话 +
            // 调模型不能包进 MainActor.run——Xcode 26 下异步闭包的重载
            // 决议会失败（旧 187 行错：Cannot pass function of type
            // '@Sendable () async throws -> (_, _)'）；改用
            // `Task { @MainActor in }`，无论 `LanguageModelSession` /
            // `respond(to:)` 在该 SDK 下是否要求 MainActor 隔离都能编过
            // （不要求时在主线程跑也合法）。`respond(to:)` 本身会挂起，
            // 不占主线程。唯一捕获是 Sendable 的 `prompt` String。
            // 顺序不变：先查可用性，不可用时抛原来的中文原因。
            let unavailableReason = MainActor.run {
                OnDeviceAvailability.unavailableReason(from: SystemLanguageModel.default.availability)
            }
            if let reason = unavailableReason {
                throw AIClientError.onDeviceUnavailable(reason.message)
            }
            let (summary, keyPoints) = try await Task { @MainActor in
                let session = LanguageModelSession()
                let response = try await session.respond(to: prompt)
                return Self.splitOnDeviceResponse(response.content)
            }.value
            return AIInterpretation.onDeviceSummary(
                paperID: paper.id, summary: summary, keyPoints: keyPoints)
        } catch let error as AIClientError {
            throw error
        } catch {
            throw AIClientError.onDeviceUnavailable("设备端解读失败：\(error.userFacingMessage)")
        }
#else
        throw AIClientError.onDeviceUnavailable("当前系统不支持 Apple Intelligence 设备端模型，请改用通用 API 模型。")
#endif
    }

    /// 把设备端返回切成短摘要 + 关键点列表（按“关键点：”分段）。
    static func splitOnDeviceResponse(_ text: String) -> (String, [String]) {
        let marker = "关键点："
        guard let range = text.range(of: marker) else {
            return (text.trimmingCharacters(in: .whitespacesAndNewlines), [])
        }
        let summary = String(text[..<range.lowerBound])
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let points = String(text[range.upperBound...])
            .components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines)
                .trimmingCharacters(in: CharacterSet(charactersIn: "-•* ")) }
            .filter { !$0.isEmpty }
        return (summary.isEmpty ? "未核实" : summary, points)
    }

    // MARK: - 通用 API 模型（OpenAI 兼容，直连用户自己的端点）

    func interpretViaProvider(paper: Paper, fullText: String? = nil,
                              config: AIConfig, apiKey: String) async throws -> AIInterpretation {
        guard let url = URL(string: config.baseURL.trimmingCharacters(in: .whitespacesAndNewlines))
            .flatMap({ $0.scheme != nil ? $0 : nil })?
            .appendingPathComponent("chat/completions") else {
            throw AIClientError.notConfigured("base_url 不是合法地址，请在设置 → AI 解读里检查。")
        }
        let systemPrompt = """
        你是一名学术论文解读助手。只根据用户提供的论文内容作答，不编造未提供的事实。\
        输出必须是严格的 JSON 对象（不要用代码块包裹），包含以下 6 个字段，\
        每个字段都是 {"text": "...", "quotes": ["..."]}：research_question（研究问题）、\
        logic_chain（逻辑链）、method_deep_dive（方法解读）、\
        validation_methods（验证方法）、limitations（局限）、\
        reusable_points（可借鉴点）。每个 quotes 里的引用必须是所给原文中逐字出现的句子，\
        不得改写、不得编造。没有全文时，method_deep_dive 与 validation_methods 的 text 写“未核实”，\
        quotes 为空数组。全文细节无法确认时同样写“未核实”，不要猜测。
        """
        var userPrompt = "标题：\(paper.title)\n摘要：\(paper.abstract ?? "（无摘要）")"
        if let fullText, !fullText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            userPrompt += "\n全文（开放获取来源，仅供参考）：\n\(String(fullText.prefix(20000)))"
        } else {
            userPrompt += "\n全文：未提供（仅按标题与摘要解读；方法与验证细节写“未核实”）。"
        }
        let body: [String: Any] = [
            "model": config.model,
            "messages": [
                ["role": "system", "content": systemPrompt],
                ["role": "user", "content": userPrompt],
            ],
            "temperature": 0.2,
            "max_tokens": 2000,
        ]
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        request.timeoutInterval = 60
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let urlError as URLError where urlError.code == .timedOut {
            throw AIClientError.timeout
        } catch {
            throw AIClientError.backendUnavailable("网络请求失败：\(error.userFacingMessage)")
        }
        guard let http = response as? HTTPURLResponse else { throw AIClientError.invalidResponse }
        switch http.statusCode {
        case 200..<300:
            break
        case 401:
            throw AIClientError.unauthorized
        case 429:
            throw AIClientError.rateLimited
        default:
            throw AIClientError.backendUnavailable("AI 服务返回 HTTP \(http.statusCode)。")
        }
        guard let content = try? JSONDecoder().decode(ChatCompletionsResponse.self, from: data).choices.first?.message.content,
              !content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw AIClientError.invalidResponse
        }
        return try Self.parseProviderJSON(content, paper: paper, fullText: fullText,
                                          engine: .api, model: config.model)
    }

    /// 解析模型返回的 JSON：六字段齐全、quote 逐字核验、缺全文时方法与
    /// 验证字段强制“未核实”。解析失败即丢弃，不编内容。
    static func parseProviderJSON(_ raw: String, paper: Paper, fullText: String?,
                                  engine: AIEngine, model: String) throws -> AIInterpretation {
        let stripped = stripCodeFence(raw)
        guard let data = stripped.data(using: .utf8) else { throw AIClientError.invalidResponse }
        let decoder = JSONDecoder()
        guard let fields = try? decoder.decode([String: AIInterpretationField].self, from: data) else {
            throw AIClientError.invalidResponse
        }
        let sourceText = [paper.title, paper.abstract ?? "", fullText ?? ""].joined(separator: "\n")
        let hasFullText = !(fullText ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        func verified(_ name: String) -> AIInterpretationField {
            var field = fields[name] ?? AIInterpretationField(text: "", quotes: [])
            field.quotes = field.quotes.filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && sourceText.contains($0) }
            if field.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                field.text = "未核实"
            }
            return field
        }
        var method = verified("method_deep_dive")
        var validation = verified("validation_methods")
        if !hasFullText {
            method = .notVerified
            validation = .notVerified
        }
        return AIInterpretation(
            paperID: paper.id,
            basis: hasFullText ? "full_text" : "abstract",
            engine: engine,
            model: model,
            researchQuestion: verified("research_question"),
            logicChain: verified("logic_chain"),
            methodDeepDive: method,
            validationMethods: validation,
            limitations: verified("limitations"),
            reusablePoints: verified("reusable_points"))
    }

    static func stripCodeFence(_ text: String) -> String {
        var result = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if result.hasPrefix("```") {
            result = result.dropFirst(3).trimmingCharacters(in: .whitespacesAndNewlines)
            if result.hasPrefix("json") { result = String(result.dropFirst(4)) }
            if result.hasSuffix("```") { result = String(result.dropLast(3)) }
        }
        return result.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    // MARK: - 后端 /ai/interpret（后端用自己的环境变量 Key）

    func interpretViaBackend(paper: Paper, backendBaseURL: String) async throws -> AIInterpretation {
        guard let base = URL(string: backendBaseURL).flatMap({ $0.scheme != nil ? $0 : nil }) else {
            throw AIClientError.backendUnavailable("后端地址未配置或不合法。")
        }
        var request = URLRequest(url: base.appendingPathComponent("/api/v1/ai/interpret"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["paper_id": paper.id])
        request.timeoutInterval = 60
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await session.data(for: request)
        } catch let urlError as URLError where urlError.code == .timedOut {
            throw AIClientError.timeout
        } catch {
            throw AIClientError.backendUnavailable("网络请求失败：\(error.userFacingMessage)")
        }
        guard let http = response as? HTTPURLResponse else { throw AIClientError.invalidResponse }
        switch http.statusCode {
        case 200..<300:
            break
        case 404:
            throw AIClientError.backendUnavailable("后端找不到这篇论文（404）。")
        case 429:
            throw AIClientError.rateLimited
        case 503:
            throw AIClientError.notConfigured("后端未配置 AI Key。请在后端设置 SCHOLARFEED_AI_API_KEY 与 SCHOLARFEED_AI_MODEL，或在设置 → AI 解读里配自己的 Key。")
        default:
            throw AIClientError.backendUnavailable("后端返回 HTTP \(http.statusCode)。")
        }
        do {
            var interpretation = try JSONDecoder().decode(AIInterpretation.self, from: data)
            interpretation.engine = .api
            return interpretation
        } catch {
            throw AIClientError.invalidResponse
        }
    }
}

// MARK: - OpenAI 兼容 chat completions 响应（只取第一条选择）

private struct ChatCompletionsResponse: Decodable {
    var choices: [ChatChoice]

    struct ChatChoice: Decodable {
        var message: ChatMessage
    }

    struct ChatMessage: Decodable {
        var content: String
    }
}
