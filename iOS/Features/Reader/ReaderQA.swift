import SwiftUI

/// 就这篇问答（2026-11-30，Reader 第一档能力）。
///
/// 一个输入框 + “问这篇”按钮，手动触发才跑（不自动问、不在点开
/// 时跑）。调 POST /api/v1/ai/ask {paper_id, question}，回答只按
/// 这篇论文给：答不出时后端原样返回“这篇论文里没提到”
/// （basis 只会是 "abstract" | "full_text"，没有 "not_found"），
/// 前端照原文显示，不编答案、不拿通用知识凑数。每条回答都显示
/// 引擎/模型与依据（全文 / 摘要）。
///
/// 问答历史按这篇论文存在 UserDefaults，重启后还在（最近 20 条，
/// 再多就把最早的顶掉）。问题为空、未配 AI（没配后端、后端报
/// 503 没配 Key）时给明确提示，不发请求、不静默失败。

// MARK: - 历史记录（按论文存本地）

struct PaperQAEntry: Codable, Identifiable, Hashable {
    var id: UUID
    var question: String
    var answer: String
    var quotes: [String]
    var basis: String
    var model: String
    var askedAt: Date

    init(question: String, answer: PaperAnswer) {
        self.id = UUID()
        self.question = question
        self.answer = answer.answer
        self.quotes = answer.quotes
        self.basis = answer.basis
        self.model = answer.model
        self.askedAt = Date()
    }

    /// 答不出：空答案，或后端原样返回“这篇论文里没提到”
    /// （NOT_MENTIONED，见 PaperAnswer.notMentioned）。显示时一律写
    /// “这篇论文里没提到”，不展示空答案。
    var isNotFound: Bool {
        let clean = answer.trimmingCharacters(in: .whitespacesAndNewlines)
        return clean.isEmpty || clean == PaperAnswer.notMentioned
    }

    var basisLabel: String {
        switch basis {
        case "full_text": return "全文"
        case "abstract": return "摘要"
        default: return basis.isEmpty ? "未知" : basis
        }
    }
}

enum PaperQAStore {
    private static let maxEntries = 20

    private static func key(paperID: String) -> String {
        "scholarfeed.qa.\(paperID)"
    }

    static func load(paperID: String) -> [PaperQAEntry] {
        guard let data = UserDefaults.standard.data(forKey: key(paperID: paperID)),
              let entries = try? JSONDecoder().decode([PaperQAEntry].self, from: data) else {
            return []
        }
        return entries
    }

    static func append(paperID: String, entry: PaperQAEntry) {
        var entries = load(paperID: paperID)
        entries.append(entry)
        if entries.count > maxEntries {
            entries.removeFirst(entries.count - maxEntries)
        }
        guard let data = try? JSONEncoder().encode(entries) else { return }
        UserDefaults.standard.set(data, forKey: key(paperID: paperID))
    }
}

// MARK: - 问答区

struct PaperQASection: View {
    var paper: Paper
    var backendBaseURL: String

    @State private var question = ""
    @State private var entries: [PaperQAEntry] = []
    @State private var isAsking = false
    @State private var errorMessage: String?
    @FocusState private var isQuestionFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("就这篇问答").font(.headline)
            Text("只按这篇论文回答，答不出就直说没提到，不拿通用知识凑数。")
                .font(.caption).foregroundStyle(.secondary)
            ForEach(entries) { entry in
                qaEntryRow(entry)
            }
            TextField("问这篇论文…", text: $question, axis: .vertical)
                .lineLimit(1...4)
                .textFieldStyle(.roundedBorder)
                .focused($isQuestionFocused)
                .disabled(isAsking)
            if isAsking {
                ProgressView("正在问这篇…").font(.caption)
            } else if let errorMessage {
                Text(errorMessage).font(.caption).foregroundStyle(.secondary)
            }
            Button("问这篇") { Task { await ask() } }
                .buttonStyle(.borderedProminent)
                .disabled(isAsking || question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("完成") { isQuestionFocused = false }
            }
        }
        .onAppear {
            entries = PaperQAStore.load(paperID: paper.id)
        }
    }

    @ViewBuilder
    private func qaEntryRow(_ entry: PaperQAEntry) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(entry.question).font(.subheadline.weight(.semibold))
            if entry.isNotFound {
                Text("这篇论文里没提到。")
                    .font(.body).foregroundStyle(.secondary)
            } else {
                Text(entry.answer).font(.body)
                ForEach(entry.quotes, id: \.self) { quote in
                    Text("“\(quote)”").font(.caption).foregroundStyle(.secondary)
                }
            }
            Text("模型：\(entry.model.isEmpty ? "未知" : entry.model) · 依据：\(entry.basisLabel) · \(SFDateFormatting.dateString(entry.askedAt))")
                .font(.caption2).foregroundStyle(.tertiary)
        }
        .padding(12)
        .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    /// 手动触发：问题为空、未配后端时先给明确提示，不发请求。
    /// 后端 400 表示问题无效或这篇论文在后端无法定位；503 表示
    /// 后端没配 AI Key；404 表示后端找不到这篇论文。
    private func ask() async {
        let clean = question.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else {
            errorMessage = "问题为空，请先输入问题。"
            return
        }
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            errorMessage = "问答不可用：未配置后端地址。请在设置里填写后端地址。"
            return
        }
        let client = APIClient(baseURLString: backendBaseURL)
        guard client.isConfigured else {
            errorMessage = "问答不可用：后端地址无效，请在设置里检查。"
            return
        }
        isAsking = true
        errorMessage = nil
        defer { isAsking = false }
        do {
            let answer = try await withTimeout(seconds: 60) {
                try await client.askPaper(id: paper.id, question: clean)
            }
            let entry = PaperQAEntry(question: clean, answer: answer)
            PaperQAStore.append(paperID: paper.id, entry: entry)
            entries.append(entry)
            if entries.count > 20 {
                entries.removeFirst(entries.count - 20)
            }
            question = ""
        } catch let error as APIClient.APIError {
            switch error {
            case .notFound:
                errorMessage = "问答失败：后端找不到这篇论文（404）。"
            case .badStatus(let code) where code == 400:
                errorMessage = "问答失败：后端无法定位这篇论文（400），请检查这篇论文是否已在后端入库。"
            case .unauthorized:
                errorMessage = "问答失败：后端返回 401（未授权），请检查后端配置，稍后重试。"
            case .rateLimited:
                errorMessage = "问答失败：AI 请求过于频繁（429），请稍等片刻再试。"
            case .serverError(let code) where code == 503:
                errorMessage = "问答不可用：后端未配置 AI Key。请在后端设置 AI Key，或在设置 → AI 解读里配自己的 Key。"
            case .serverError(let code) where code == 502:
                errorMessage = "问答失败：后端 AI 暂不可用（502），请稍后重试。"
            case .serverError(let code) where code == 500:
                errorMessage = "问答失败：后端出错（500），请稍后重试。"
            case .serverError(let code) where code == 504:
                errorMessage = "问答超时（504），请检查网络后重试。"
            case .timeout:
                errorMessage = "问答超时，请检查网络后重试。"
            case .offline:
                errorMessage = "问答失败：无网络连接，请检查网络后重试。"
            case .badStatus(let code):
                errorMessage = "问答失败：后端返回 HTTP \(code)。"
            default:
                errorMessage = "问答失败：\(error.errorDescription ?? error.userFacingMessage)"
            }
        } catch {
            errorMessage = "问答失败：\(error.userFacingMessage)"
        }
    }
}
