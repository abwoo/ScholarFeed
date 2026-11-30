import SwiftUI

/// 引用链（2026-11-30，第二档能力，A 组）。
///
/// Reader 里一个“引用”区，分“参考文献”与“被引”两栏：
/// - GET /api/v1/papers/{id}/references：这篇引用了谁（Crossref
///   references，OpenAlex referenced_works 兜底）；
/// - GET /api/v1/papers/{id}/cited_by：谁引用了它（OpenAlex）。
///
/// 诚实规则（与后端 ingestion/citations.py 一致）：
/// - 后端 status 不是 "ok" 时不展示空列表冒充“没有引用”，而是
///   原样显示后端的中文原因（限流 / 未核实 / 未收录）；
/// - 标题缺失的引用显示“标题未知”，不编标题；
/// - 点其中一篇：先按 DOI 查库里有没有（GET /api/v1/papers/{doi}），
///   有就直接进那篇的 Reader；库里没有就给原文链接（doi.org），
///   不编、不跳转到不存在的详情页。
///
/// 本文件自带 URLSession 请求（不依赖 APIClient 里尚未接入的新
/// 方法，见 A 组汇报里的接入代码；上层接入 APIClient 方法后可把
/// `fetchCitationList` / `lookupPaperInLibrary` 换成那两个调用，
/// 其余代码不用动）。加载 30 秒超时，失败给中文原因 + 重试。

// MARK: - 数据模型（后端 GET .../references 与 .../cited_by 的返回）

struct CitationItem: Decodable, Identifiable, Hashable {
    var title: String?
    var authors: [String]
    var year: Int?
    var doi: String?
    var url: String?
    var source: String?

    var id: String { doi ?? url ?? title ?? UUID().uuidString }

    var displayTitle: String {
        guard let title, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return "标题未知"
        }
        return title
    }

    var metaLine: String {
        var parts: [String] = []
        if !authors.isEmpty {
            parts.append(authors.count == 1 ? authors[0] : "\(authors[0]) 等 \(authors.count) 人")
        }
        if let year { parts.append(String(year)) }
        if let source, !source.isEmpty {
            parts.append(source == "crossref" ? "Crossref" : source == "openalex" ? "OpenAlex" : source)
        }
        return parts.joined(separator: " · ")
    }

    var doiURL: URL? {
        guard let doi, !doi.isEmpty else { return nil }
        return DOIURL.url(for: doi)
    }

    var linkURL: URL? {
        if let url, !url.isEmpty, let link = SafeURL.url(from: url) { return link }
        return doiURL
    }

    enum CodingKeys: String, CodingKey {
        case title, authors, year, doi, url, source
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        title = try container.decodeIfPresent(String.self, forKey: .title)
        authors = try container.decodeIfPresent([String].self, forKey: .authors) ?? []
        year = try container.decodeIfPresent(Int.self, forKey: .year)
        doi = try container.decodeIfPresent(String.self, forKey: .doi)
        url = try container.decodeIfPresent(String.self, forKey: .url)
        source = try container.decodeIfPresent(String.self, forKey: .source)
    }
}

struct CitationListResponse: Decodable {
    var status: String
    var items: [CitationItem]
    var reason: String?
    var source: String?
    var fromCache: Bool

    enum CodingKeys: String, CodingKey {
        case status, items, reason, source
        case fromCache = "from_cache"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        status = try container.decodeIfPresent(String.self, forKey: .status) ?? ""
        items = try container.decodeIfPresent([CitationItem].self, forKey: .items) ?? []
        reason = try container.decodeIfPresent(String.self, forKey: .reason)
        source = try container.decodeIfPresent(String.self, forKey: .source)
        fromCache = try container.decodeIfPresent(Bool.self, forKey: .fromCache) ?? false
    }
}

/// 引用链的网络错误：状态码保留在 case 里，不吞成通用的
/// `URLError(.badServerResponse)`（原先所有非 404 错误都丢状态码，
/// 调用方只能给一句通用失败）。
enum CitationError: Error, LocalizedError {
    case invalidBackendURL
    case notFound
    case rateLimited
    case timeout
    case sourceUnavailable(Int)
    case badStatus(Int)
    case invalidResponse

    var errorDescription: String? {
        switch self {
        case .invalidBackendURL: return "后端地址无效，请在设置里检查。"
        case .notFound: return "后端找不到这篇论文（404）。"
        case .rateLimited: return "引用来源限流（429），请稍后重试。"
        case .timeout: return "引用加载超时，请检查网络后重试。"
        case .sourceUnavailable(let code): return "引用来源暂不可用（HTTP \(code)），请稍后重试。"
        case .badStatus(let code): return "引用加载失败：后端返回 HTTP \(code)，请稍后重试。"
        case .invalidResponse: return "引用加载失败：服务器返回了无法识别的内容，请稍后重试。"
        }
    }
}

// MARK: - 引用区

struct PaperCitationsSection: View {
    var paper: Paper
    var backendBaseURL: String

    private enum Direction: String, CaseIterable, Identifiable {
        case references = "references"
        case citedBy = "cited_by"

        var id: String { rawValue }
        var label: String {
            switch self {
            case .references: return "参考文献"
            case .citedBy: return "被引"
            }
        }
        var path: String {
            switch self {
            case .references: return "references"
            case .citedBy: return "cited_by"
            }
        }
    }

    private enum CitationsState {
        case idle
        case loading
        case loaded(CitationListResponse)
        case failed(String)
    }

    @State private var direction: Direction = .references
    @State private var states: [Direction: CitationsState] = [:]
    @State private var selectedPaper: Paper?
    @State private var openingCitation: CitationItem?
    @State private var openNotice: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("引用").font(.headline)
            Picker("引用方向", selection: $direction) {
                ForEach(Direction.allCases) { dir in
                    Text(dir.label).tag(dir)
                }
            }
            .pickerStyle(.segmented)
            .onChange(of: direction) { _, newValue in
                Task { await load(direction: newValue) }
            }
            switch states[direction] ?? .idle {
            case .idle:
                Text("引用尚未加载。").font(.caption).foregroundStyle(.secondary)
            case .loading:
                ProgressView("正在加载\(direction.label)中…").font(.caption)
            case .loaded(let response):
                if response.status != "ok" {
                    // 后端明确说拿不到：原样显示中文原因，不装作“没有引用”。
                    Text((response.reason ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                         ? "引用暂不可用，请稍后重试。"
                         : response.reason ?? "引用暂不可用，请稍后重试。")
                        .font(.caption).foregroundStyle(.secondary)
                    Button("重试") { Task { await load(direction: direction, force: true) } }
                        .buttonStyle(.bordered)
                } else if response.items.isEmpty {
                    Text(direction == .references ? "这篇没有可查到的参考文献。" : "暂无论文引用这篇。")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    Text("共 \(response.items.count) 条")
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(response.items) { item in
                        citationRow(item)
                    }
                }
            case .failed(let reason):
                Text(reason).font(.caption).foregroundStyle(.secondary)
                Button("重试") { Task { await load(direction: direction, force: true) } }
                    .buttonStyle(.bordered)
            }
            if let openNotice {
                Text(openNotice).font(.caption).foregroundStyle(.secondary)
            }
        }
        .task(id: paper.id) { await load(direction: direction) }
        .navigationDestination(item: $selectedPaper) { target in
            ReaderView(paper: target)
        }
    }

    @ViewBuilder
    private func citationRow(_ item: CitationItem) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Button {
                Task { await openCitation(item) }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.displayTitle)
                        .font(.body)
                        .multilineTextAlignment(.leading)
                    if !item.metaLine.isEmpty {
                        Text(item.metaLine).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            .buttonStyle(.plain)
            .disabled(openingCitation == item)
            if openingCitation == item {
                ProgressView("正在查找…").font(.caption)
            } else if let linkURL = item.linkURL {
                Link("打开原文", destination: linkURL).font(.caption)
            }
        }
        .padding(12)
        .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    /// 点其中一篇：先按 DOI 查库里有没有，有就进 Reader；库里没有
    /// 就明说，并留原文链接（行里的“打开原文”）给用户自己点。
    private func openCitation(_ item: CitationItem) async {
        openNotice = nil
        guard let doi = item.doi, !doi.isEmpty else {
            openNotice = "这条引用没有 DOI，无法在库中查找，可点下方的“打开原文”。"
            return
        }
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            openNotice = "未配置后端地址，无法在库中查找。"
            return
        }
        openingCitation = item
        defer { openingCitation = nil }
        do {
            if let found = try await withTimeout(seconds: 30, operation: {
                try await lookupPaperInLibrary(doi: doi)
            }) {
                selectedPaper = found
            } else {
                openNotice = "库中暂无这篇，可点“打开原文”查看。"
            }
        } catch {
            openNotice = "在库中查找失败：\(error.userFacingMessage)"
        }
    }

    private func load(direction: Direction, force: Bool = false) async {
        if !force, case .loaded = states[direction] { return }
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            states[direction] = .failed("引用暂不可用：未配置后端。可在设置里填写后端地址。")
            return
        }
        states[direction] = .loading
        do {
            let response = try await withTimeout(seconds: 30) {
                try await fetchCitationList(direction: direction)
            }
            states[direction] = .loaded(response)
        } catch {
            states[direction] = .failed("引用加载失败：\(error.userFacingMessage)")
        }
    }

    // MARK: - 网络（自带 URLSession；见文件头注释的接入说明）

    private func fetchCitationList(direction: Direction) async throws -> CitationListResponse {
        guard let base = URL(string: backendBaseURL), base.scheme != nil else {
            throw CitationError.invalidBackendURL
        }
        // paper.id 可能是 DOI：按段编码（`?` `#` 也编码，斜杠保留），
        // 不直接插原始值，不依赖后端 `:path` 兜底。
        let encodedID = DOIURL.encodedPath(for: paper.id)
        let url = base.appendingPathComponent("/api/v1/papers/\(encodedID)/\(direction.path)")
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response): (Data, URLResponse)
        do {
            (data, response) = try await URLSession.shared.data(for: request)
        } catch let urlError as URLError {
            switch urlError.code {
            case .timedOut: throw CitationError.timeout
            default: throw CitationError.invalidResponse
            }
        }
        guard let http = response as? HTTPURLResponse else { throw CitationError.invalidResponse }
        switch http.statusCode {
        case 200..<300:
            break
        case 404:
            throw CitationError.notFound
        case 429:
            throw CitationError.rateLimited
        case 500...599:
            throw CitationError.sourceUnavailable(http.statusCode)
        default:
            throw CitationError.badStatus(http.statusCode)
        }
        do {
            return try JSONDecoder().decode(CitationListResponse.self, from: data)
        } catch {
            throw CitationError.invalidResponse
        }
    }

    private func lookupPaperInLibrary(doi: String) async throws -> Paper? {
        guard let base = URL(string: backendBaseURL), base.scheme != nil else {
            throw CitationError.invalidBackendURL
        }
        // DOI 按段编码后拼路径（`DOIURL.encodedPath`），不插原始值，
        // 不依赖后端 `:path` 兜底。
        let url = base.appendingPathComponent("/api/v1/papers/\(DOIURL.encodedPath(for: doi))")
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { return nil }
        if http.statusCode == 404 { return nil }
        guard (200..<300).contains(http.statusCode) else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Paper.self, from: data)
    }
}
