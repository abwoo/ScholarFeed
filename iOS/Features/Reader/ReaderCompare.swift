import SwiftUI

/// 跨篇对比（2026-11-30，第二档能力，A 组）。
///
/// Library / Today 里多选 2–5 篇后点“对比”进这个表页（入口见
/// A 组汇报里的接入代码，本文件只提供表页本身）：
/// POST /api/v1/ai/compare {paper_ids}，返回一张五列表——研究问题、
/// 方法、数据、结果、局限，行为各篇。
///
/// 诚实规则（与后端 routers/compare.py + routers/ai.py 的
/// parse_comparison 一致）：
/// - 没有出处（无逐字 quote）的格子后端直接写“未提及”，前端原样
///   显示，不补写、不拿别篇的内容凑；
/// - 每格点一下看原文出处：弹出该格的 quotes 与来源篇名，quote
///   是后端校验过逐字出自该篇的句子；
/// - 表可横向滚动（列多时不挤压），每列等宽，标题行固定篇名。
///
/// 手动触发才跑：点进表页才发一次请求；同一组论文再次点开直接
/// 复用——后端按 comparison_id 缓存 7 天，前端也按同一组 id 在
/// UserDefaults 里留一份 7 天缓存（见 PaperComparisonStore），
/// 两层复用都不重复花钱。

// MARK: - 数据模型（后端 POST /ai/compare 的返回）

struct CompareCell: Codable, Hashable {
    var text: String
    var quotes: [String]

    /// 后端无出处时写“未提及”：显示时灰色，不可点出出处。
    var isNotMentioned: Bool {
        text.trimmingCharacters(in: .whitespacesAndNewlines) == "未提及"
            || quotes.isEmpty
    }

    enum CodingKeys: String, CodingKey {
        case text, quotes
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        text = try container.decodeIfPresent(String.self, forKey: .text) ?? "未提及"
        quotes = try container.decodeIfPresent([String].self, forKey: .quotes) ?? []
    }
}

struct PaperComparison: Codable {
    var comparisonID: String
    var paperIDs: [String]
    var columns: [String]
    var papers: [String: [String: CompareCell]]
    var model: String
    var fromCache: Bool

    static let columnLabels: [String: String] = [
        "research_question": "研究问题",
        "method": "方法",
        "data": "数据",
        "results": "结果",
        "limitations": "局限",
    ]

    static let defaultColumns = [
        "research_question", "method", "data", "results", "limitations",
    ]

    var orderedColumns: [String] {
        columns.isEmpty ? Self.defaultColumns : columns
    }

    func label(for column: String) -> String {
        Self.columnLabels[column] ?? column
    }

    enum CodingKeys: String, CodingKey {
        case paperIDs = "paper_ids"
        case comparisonID = "comparison_id"
        case columns, papers, model
        case fromCache = "from_cache"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        comparisonID = try container.decodeIfPresent(String.self, forKey: .comparisonID) ?? ""
        paperIDs = try container.decodeIfPresent([String].self, forKey: .paperIDs) ?? []
        columns = try container.decodeIfPresent([String].self, forKey: .columns) ?? Self.defaultColumns
        papers = try container.decodeIfPresent([String: [String: CompareCell]].self, forKey: .papers) ?? [:]
        model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
        fromCache = try container.decodeIfPresent(Bool.self, forKey: .fromCache) ?? false
    }
}

// MARK: - 本地缓存（同一组论文 7 天内直接复用，不重复调用）

enum PaperComparisonStore {
    private static let ttl: TimeInterval = 7 * 24 * 60 * 60

    private static func key(paperIDs: [String]) -> String {
        "scholarfeed.compare." + paperIDs.sorted().joined(separator: "|")
    }

    private struct Entry: Codable {
        var data: Data
        var savedAt: Date
    }

    static func load(paperIDs: [String]) -> PaperComparison? {
        guard let raw = UserDefaults.standard.data(forKey: key(paperIDs: paperIDs)),
              let entry = try? JSONDecoder().decode(Entry.self, from: raw),
              Date().timeIntervalSince(entry.savedAt) <= ttl else {
            return nil
        }
        return try? JSONDecoder().decode(PaperComparison.self, from: entry.data)
    }

    static func save(_ comparison: PaperComparison, paperIDs: [String]) {
        guard let data = try? JSONEncoder().encode(comparison) else { return }
        let entry = Entry(data: data, savedAt: Date())
        guard let raw = try? JSONEncoder().encode(entry) else { return }
        UserDefaults.standard.set(raw, forKey: key(paperIDs: paperIDs))
    }
}

// MARK: - 对比表页

struct CompareTableView: View {
    var papers: [Paper]
    var backendBaseURL: String

    private enum CompareState {
        case idle
        case loading
        case loaded(PaperComparison)
        case failed(String)
    }

    @State private var state: CompareState = .idle
    @State private var selectedCell: SelectedCell?

    private struct SelectedCell: Identifiable, Hashable {
        var paperTitle: String
        var columnLabel: String
        var text: String
        var quotes: [String]

        var id: String { "\(paperTitle)|\(columnLabel)|\(text)" }
    }

    private var paperIDs: [String] { papers.map(\.id) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("跨篇对比").font(.title2.weight(.bold))
                Text("共 \(papers.count) 篇 · 列：研究问题、方法、数据、结果、局限。点一个格子看它的原文出处。")
                    .font(.caption).foregroundStyle(.secondary)
                switch state {
                case .idle:
                    Text("对比尚未加载。").font(.caption).foregroundStyle(.secondary)
                case .loading:
                    ProgressView("正在对比…").font(.caption)
                case .loaded(let comparison):
                    if comparison.fromCache {
                        Text("已缓存的结果，未重复调用。")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    if !comparison.model.isEmpty {
                        Text("模型：\(comparison.model)")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    comparisonTable(comparison)
                case .failed(let reason):
                    Text(reason).font(.caption).foregroundStyle(.secondary)
                    Button("重试") { Task { await load(force: true) } }
                        .buttonStyle(.bordered)
                }
            }
            .padding()
        }
        .navigationTitle("对比")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .sheet(item: $selectedCell) { cell in
            NavigationStack {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        Text(cell.columnLabel).font(.headline)
                        Text("来源：\(cell.paperTitle)")
                            .font(.caption).foregroundStyle(.secondary)
                        Text(cell.text).font(.body)
                        if !cell.quotes.isEmpty {
                            Text("原文出处").font(.subheadline.weight(.semibold))
                            ForEach(cell.quotes, id: \.self) { quote in
                                Text("“\(quote)”")
                                    .font(.body)
                                    .padding(12)
                                    .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            }
                        }
                    }
                    .padding()
                }
                .navigationTitle("格子出处")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("完成") { selectedCell = nil }
                    }
                }
            }
        }
    }

    /// 横向滚动的对比表：第一列是行头（五列名），其后每篇一列，
    /// 列宽固定 220，窄屏不挤压；“未提及”的格子灰色显示。
    @ViewBuilder
    private func comparisonTable(_ comparison: PaperComparison) -> some View {
        ScrollView(.horizontal, showsIndicators: true) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .top, spacing: 0) {
                    Text("").frame(width: 88, alignment: .leading)
                    ForEach(papers) { paper in
                        Text(paper.title)
                            .font(.subheadline.weight(.semibold))
                            .lineLimit(3)
                            .frame(width: 220, alignment: .leading)
                            .padding(8)
                    }
                }
                .background(Color.secondary.opacity(0.08))
                Divider()
                ForEach(comparison.orderedColumns, id: \.self) { column in
                    HStack(alignment: .top, spacing: 0) {
                        Text(comparison.label(for: column))
                            .font(.subheadline.weight(.semibold))
                            .frame(width: 88, alignment: .leading)
                            .padding(8)
                        ForEach(papers) { paper in
                            let cell = comparison.papers[paper.id]?[column]
                            cellView(cell, paperTitle: paper.title,
                                     columnLabel: comparison.label(for: column))
                                .frame(width: 220, alignment: .topLeading)
                                .padding(8)
                        }
                    }
                    Divider()
                }
            }
        }
    }

    @ViewBuilder
    private func cellView(_ cell: CompareCell?, paperTitle: String, columnLabel: String) -> some View {
        if let cell {
            if cell.isNotMentioned {
                Text("未提及").font(.body).foregroundStyle(.secondary)
            } else {
                Button {
                    selectedCell = SelectedCell(paperTitle: paperTitle, columnLabel: columnLabel,
                                                text: cell.text, quotes: cell.quotes)
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(cell.text).font(.body).multilineTextAlignment(.leading)
                        Text("点一下看出处（\(cell.quotes.count) 条）")
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                }
                .buttonStyle(.plain)
            }
        } else {
            Text("未提及").font(.body).foregroundStyle(.secondary)
        }
    }

    /// 手动触发：进页才跑一次；同一组先读本地缓存，命中就不发请求；
    /// “重试”强制重跑（仍走后端缓存，同一 comparison_id 不重复花钱）。
    private func load(force: Bool = false) async {
        guard (2...5).contains(papers.count) else {
            state = .failed("对比需要 2–5 篇论文，当前选了 \(papers.count) 篇。")
            return
        }
        if !force, let cached = PaperComparisonStore.load(paperIDs: paperIDs) {
            state = .loaded(cached)
            return
        }
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            state = .failed("对比不可用：未配置后端地址。请在设置里填写后端地址。")
            return
        }
        state = .loading
        do {
            let comparison = try await withTimeout(seconds: 60) {
                try await fetchComparison()
            }
            PaperComparisonStore.save(comparison, paperIDs: paperIDs)
            state = .loaded(comparison)
        } catch {
            state = .failed("对比失败：\((error as? LocalizedError)?.errorDescription ?? error.localizedDescription)")
        }
    }

    // MARK: - 网络（自带 URLSession；见文件头注释的接入说明）

    private func fetchComparison() async throws -> PaperComparison {
        guard let base = URL(string: backendBaseURL), base.scheme != nil else {
            throw URLError(.badURL)
        }
        let url = base.appendingPathComponent("/api/v1/ai/compare")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 60
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        struct CompareRequestBody: Encodable {
            var paperIDs: [String]
            enum CodingKeys: String, CodingKey {
                case paperIDs = "paper_ids"
            }
        }
        request.httpBody = try JSONEncoder().encode(CompareRequestBody(paperIDs: paperIDs))
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        if http.statusCode == 400 {
            throw NSError(domain: "ScholarFeed", code: 400,
                          userInfo: [NSLocalizedDescriptionKey: "对比需要 2–5 篇论文。"])
        }
        if http.statusCode == 503 {
            throw NSError(domain: "ScholarFeed", code: 503,
                          userInfo: [NSLocalizedDescriptionKey: "后端未配置 AI Key，对比不可用。"])
        }
        guard (200..<300).contains(http.statusCode) else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(PaperComparison.self, from: data)
    }
}
