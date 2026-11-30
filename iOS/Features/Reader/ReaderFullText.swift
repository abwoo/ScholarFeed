import SwiftUI

/// 全文阅读区（2026-11-30，Reader 第一档能力）。
///
/// 位置：摘要下面、AI 解读上面。加载逻辑与摘要区同款，各管各的
/// 状态机，一个卡住不拖垮整页：
///
/// 1. 先读本地缓存（UserDefaults 按 paper.id 存全文 + 抓取时间，
///    7 天内直接显示，不发请求）。
/// 2. 没有缓存就调 GET /api/v1/papers/{id}/full-text，30 秒超时，
///    失败给中文原因 + 重试。后端真实返回（已按另一路的
///    Backend/api/routers/fulltext.py 对齐）：
///    {paper_id, status: "full_text" | "abstract_only",
///     source: rss_content | arxiv_html | europe_pmc | pdf | exa,
///     text, reason, ...}；没有 `has_full_text` 字段，以 status
///    为准；reason 为空字符串时当作没有原因。
/// 3. 有全文时显示全文：分段排版（原文换行原样保留）、可选中；
///    全文不太长时复用摘要的 HighlightableAbstractView 桥接，
///    选中就能高亮（同一篇的高亮列表共用）；全文过长时改用普通
///    Text + .textSelection（UITextView 在 ScrollView 里算超长
///    文本的 intrinsic 高度会很慢，长文仍可选中、只是不能点菜单
///    高亮）。没有全文时明确显示“只有摘要”+ 后端给的原因，不编正文。
///
/// Exa 抓全文（全文缺失时才出现）：
/// - 已接 Key（钥匙串里有 scholarfeed-plugin-exa-api-key，与
///   插件页“已连接”的判定一致）时，点一下调 POST
///   /api/v1/papers/{id}/fetch-full-text {allow_exa: true}，抓到后
///   存缓存、当全文显示。
/// - 未接 Key 时不给一个点了没反应的按钮：明确提示“去设置 → 插件
///   → Exa 接 Key”，并给跳转到插件页的按钮。
///
/// “用 Exa 找相关全文”：按论文标题调后端 POST
/// /api/v1/plugins/exa/search。注意：该路由在后端还不存在
/// （2026-11-30 再次核实，plugins 路由仍只有 CRUD，Exa 搜索只在
/// Backend/plugins/exa.py 里是个 Python 函数），也没有现成的 iOS
/// Exa 客户端，所以这里不另写一套直连。调用链路已按约定写好，
/// 后端接好路由就能用；接好之前点一下会明确告诉你“后端暂未提供
/// Exa 搜索接口”，不静默失败、不编结果。

// MARK: - 全文缓存（UserDefaults，7 天）

enum FullTextCache {
    private static let ttl: TimeInterval = 7 * 24 * 60 * 60

    struct Entry: Codable {
        var text: String
        var source: String?
        var fetchedAt: Date
    }

    private static func key(paperID: String) -> String {
        "scholarfeed.fullText.\(paperID)"
    }

    /// 7 天内的缓存才算有效；过期返回 nil（调用方再去拉新的）。
    static func load(paperID: String) -> Entry? {
        guard let data = UserDefaults.standard.data(forKey: key(paperID: paperID)),
              let entry = try? JSONDecoder().decode(Entry.self, from: data) else {
            return nil
        }
        guard Date().timeIntervalSince(entry.fetchedAt) < ttl else { return nil }
        guard !entry.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return entry
    }

    static func save(paperID: String, text: String, source: String?) {
        let entry = Entry(text: text, source: source, fetchedAt: Date())
        guard let data = try? JSONEncoder().encode(entry) else { return }
        UserDefaults.standard.set(data, forKey: key(paperID: paperID))
    }
}

// MARK: - Exa 接入状态（与插件页同一判定）

enum ExaAvailability {
    /// 与 PluginListView 的 refreshKeyPresence 同一口径：钥匙串里有
    /// scholarfeed-plugin-exa-api-key 即算已接 Key。Key 本身的值
    /// 从不读出、不发送（fetch-full-text 只发 {allow_exa: true}，
    /// 后端用自己的环境变量 Key）。
    static var isKeyConfigured: Bool {
        KeychainHelper.shared.read(service: "scholarfeed-plugin-exa-api-key") != nil
    }
}

// MARK: - 全文区

struct FullTextSection: View {
    var paper: Paper
    var backendBaseURL: String
    var highlights: [Highlight] = []
    var onHighlightSelected: ((NSRange, String) -> Void)? = nil
    var onTapHighlight: ((Highlight) -> Void)? = nil
    /// 跳到设置 → 插件页（ReaderView 持有 NavigationStack 的跳转）。
    var onShowPlugins: () -> Void = {}

    /// UITextView 桥接的上限：超过这个字数的正文改用普通 Text。
    /// 桥接本身能放长文，但在 ScrollView 里算超长文本的 intrinsic
    /// 高度会明显变慢；长文仍可选中复制，只是不走点菜单高亮。
    private static let highlightBridgeLimit = 12_000

    private enum FullTextState {
        case idle
        case loading
        case loaded(FullTextCache.Entry, fromCache: Bool)
        case unavailable(String)
        case failed(String)
    }

    private enum ExaSearchState {
        case idle
        case loading
        case loaded([ExaSearchResult])
        case failed(String)
    }

    @State private var state: FullTextState = .idle
    @State private var isFetchingViaExa = false
    @State private var exaFetchError: String?
    @State private var exaKeyConfigured = false
    @State private var exaSearchState: ExaSearchState = .idle

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("全文").font(.headline)
            switch state {
            case .idle:
                Text("全文尚未加载。").font(.caption).foregroundStyle(.secondary)
            case .loading:
                ProgressView("正在加载全文…").font(.caption)
            case .loaded(let entry, let fromCache):
                sourceLine(entry: entry, fromCache: fromCache)
                fullTextBody(entry.text)
            case .unavailable(let reason):
                Text("只有摘要，没有全文。\(reason)")
                    .font(.caption).foregroundStyle(.secondary)
                exaFetchBlock
                exaSearchBlock
            case .failed(let reason):
                Text(reason).font(.caption).foregroundStyle(.secondary)
                Button("重试") { Task { await loadFullText() } }
                    .buttonStyle(.bordered)
                exaSearchBlock
            }
        }
        .onAppear {
            exaKeyConfigured = ExaAvailability.isKeyConfigured
        }
        .task(id: paper.id) { await loadFullText() }
    }

    @ViewBuilder
    private func sourceLine(entry: FullTextCache.Entry, fromCache: Bool) -> some View {
        // 注意：组装 parts 的 if/append 语句不能留在 @ViewBuilder 里——
        //  builder 会把无 else 的 if 当成条件 View 分支，`append` 返回的
        // `()` 不是 View，Xcode 26 报错 Type '()' cannot conform to 'View'
        // （2026-11-30 编译修复）。组装移到下面的普通函数里，这里只留 View。
        let parts = sourceParts(entry: entry, fromCache: fromCache)
        if !parts.isEmpty {
            Text(parts.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
        }
    }

    /// 来源行文案的组装（普通函数，不是 ViewBuilder）：来源名 + 缓存说明。
    private func sourceParts(entry: FullTextCache.Entry, fromCache: Bool) -> [String] {
        var parts: [String] = []
        if let source = entry.source, !source.isEmpty { parts.append("来源：\(source)") }
        if fromCache {
            parts.append("本地缓存（于 \(SFDateFormatting.dateString(entry.fetchedAt))抓取，7 天内有效）")
        }
        return parts
    }

    /// 全文显示：不太长时复用摘要的 HighlightableAbstractView
    /// （选中即高亮，与摘要共用同一篇的高亮列表）；过长时用普通
    /// Text + .textSelection，仍可选中复制。
    @ViewBuilder
    private func fullTextBody(_ text: String) -> some View {
        if text.count <= Self.highlightBridgeLimit, let onHighlightSelected {
            HighlightableAbstractView(
                text: text,
                highlights: highlights,
                onHighlightSelected: onHighlightSelected,
                onTapHighlight: { highlight in onTapHighlight?(highlight) }
            )
        } else {
            Text(text)
                .font(.body)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            if text.count > Self.highlightBridgeLimit {
                Text("全文较长，已用普通文本显示（可选中复制）；摘要区仍可选中高亮。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    // MARK: - Exa 抓全文（全文缺失时）

    @ViewBuilder
    private var exaFetchBlock: some View {
        if isFetchingViaExa {
            ProgressView("正在用 Exa 抓全文…").font(.caption)
        } else if let exaFetchError {
            Text(exaFetchError).font(.caption).foregroundStyle(.secondary)
            Button("重试") { Task { await fetchViaExa() } }.buttonStyle(.bordered)
        } else if exaKeyConfigured {
            Button("用 Exa 抓全文") { Task { await fetchViaExa() } }
                .buttonStyle(.borderedProminent)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                Text("Exa 未接 Key，无法抓全文：去设置 → 插件 → Exa 接 Key 后再试。")
                    .font(.caption).foregroundStyle(.secondary)
                Button("去插件页接 Key") { onShowPlugins() }
                    .buttonStyle(.bordered)
            }
        }
    }

    // MARK: - Exa 找相关全文（按标题）

    @ViewBuilder
    private var exaSearchBlock: some View {
        VStack(alignment: .leading, spacing: 6) {
            switch exaSearchState {
            case .idle:
                Button("用 Exa 找相关全文") { Task { await searchExaRelated() } }
                    .buttonStyle(.bordered)
            case .loading:
                ProgressView("正在用 Exa 找相关全文…").font(.caption)
            case .loaded(let results):
                if results.isEmpty {
                    Text("Exa 没有找到与这篇标题相关的全文。")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    Text("Exa 找到的相关全文（按标题搜索，仅供参考）：")
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(results) { result in
                        VStack(alignment: .leading, spacing: 2) {
                            if let url = result.linkURL {
                                Link(result.title.isEmpty ? url.absoluteString : result.title,
                                     destination: url)
                                .font(.subheadline)
                            } else {
                                Text(result.title).font(.subheadline)
                            }
                            if let snippet = result.text, !snippet.isEmpty {
                                Text(snippet).font(.caption).foregroundStyle(.secondary)
                                    .lineLimit(3)
                            }
                        }
                    }
                }
                Button("重新搜索") { Task { await searchExaRelated() } }
                    .buttonStyle(.bordered)
            case .failed(let reason):
                Text(reason).font(.caption).foregroundStyle(.secondary)
                Button("重试") { Task { await searchExaRelated() } }
                    .buttonStyle(.bordered)
            }
        }
    }

    // MARK: - 加载

    /// 先缓存、再 GET full-text。缓存命中直接显示，不发请求；
    /// 没缓存才调后端；404（后端找不到这篇）也算“只有摘要”，
    /// 不算加载失败。
    private func loadFullText() async {
        if let cached = FullTextCache.load(paperID: paper.id) {
            state = .loaded(cached, fromCache: true)
            return
        }
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            state = .failed("全文暂不可用：未配置后端。可在设置里填写后端地址，或直接阅读上方摘要。")
            return
        }
        let client = APIClient(baseURLString: backendBaseURL)
        guard client.isConfigured else {
            state = .failed("全文暂不可用：后端地址无效，请在设置里检查。")
            return
        }
        state = .loading
        do {
            let response = try await withTimeout(seconds: 30) {
                try await client.fetchFullText(id: paper.id)
            }
            applyFullTextResponse(response)
        } catch {
            state = .failed("全文加载失败：\(error.userFacingMessage)")
        }
    }

    private func applyFullTextResponse(_ response: FullTextResponse?) {
        guard let response else {
            state = .unavailable("后端找不到这篇论文。")
            return
        }
        if response.hasFullText,
           let text = response.text,
           !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            // 缓存里存展示用的来源名（sourceLabel 已把后端 slug 译成人话）。
            FullTextCache.save(paperID: paper.id, text: text, source: response.sourceLabel)
            state = .loaded(FullTextCache.Entry(text: text, source: response.sourceLabel, fetchedAt: Date()),
                             fromCache: false)
        } else {
            state = .unavailable(response.reason ?? "这篇论文没有提供可抓取的全文。")
        }
    }

    private func fetchViaExa() async {
        guard exaKeyConfigured else { return } // 未接 Key 时按钮不出现
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              APIClient(baseURLString: backendBaseURL).isConfigured else {
            exaFetchError = "Exa 抓全文失败：未配置后端地址，请在设置里填写后端地址。"
            return
        }
        isFetchingViaExa = true
        exaFetchError = nil
        defer { isFetchingViaExa = false }
        do {
            let client = APIClient(baseURLString: backendBaseURL)
            let response = try await withTimeout(seconds: 30) {
                try await client.fetchFullTextViaExa(id: paper.id)
            }
            guard let response else {
                exaFetchError = "Exa 抓全文失败：后端找不到这篇论文（404）。"
                return
            }
            if response.hasFullText,
               let text = response.text,
               !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                FullTextCache.save(paperID: paper.id, text: text, source: response.sourceLabel)
                state = .loaded(FullTextCache.Entry(text: text, source: response.sourceLabel, fetchedAt: Date()),
                                 fromCache: false)
            } else {
                exaFetchError = "Exa 没抓到全文：\(response.reason ?? "这篇论文没有提供可抓取的全文。")"
            }
        } catch let error as APIClient.APIError {
            // 后端约定：Exa 未接通时 fetch-full-text 返回 502（不是
            // 通用的“后端出错”），直接给接 Key 的指引。
            if case .serverError(let code) = error, code == 502 {
                exaFetchError = "Exa 抓全文失败：后端未接 Exa（502）。请去设置 → 插件 → Exa 接 Key，或在后端配置 EXA_API_KEY。"
            } else if case .badStatus(let code) = error, code == 502 {
                exaFetchError = "Exa 抓全文失败：后端未接 Exa（502）。请去设置 → 插件 → Exa 接 Key，或在后端配置 EXA_API_KEY。"
            } else {
                exaFetchError = "Exa 抓全文失败：\(error.errorDescription ?? error.userFacingMessage)"
            }
        } catch {
            exaFetchError = "Exa 抓全文失败：\(error.userFacingMessage)"
        }
    }

    private func searchExaRelated() async {
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              APIClient(baseURLString: backendBaseURL).isConfigured else {
            exaSearchState = .failed("Exa 搜索不可用：未配置后端地址，请在设置里填写后端地址。")
            return
        }
        exaSearchState = .loading
        do {
            let client = APIClient(baseURLString: backendBaseURL)
            let response = try await withTimeout(seconds: 30) {
                try await client.searchExaRelated(query: paper.title)
            }
            exaSearchState = .loaded(response.results)
        } catch let error as APIClient.APIError {
            switch error {
            case .notFound:
                exaSearchState = .failed("后端暂未提供 Exa 搜索接口（/api/v1/plugins/exa/search 返回 404），等后端接好后再试。")
            case .unauthorized:
                exaSearchState = .failed("Exa 搜索失败：后端返回 401（未授权），请检查后端配置，稍后重试。")
            case .rateLimited:
                exaSearchState = .failed("Exa 搜索失败：请求过于频繁（429），请稍等片刻再试。")
            case .serverError(let code) where code == 502:
                exaSearchState = .failed("Exa 搜索失败：后端 Exa 暂不可用（502），请检查插件页的 Exa 接入，稍后重试。")
            case .serverError(let code) where code == 500:
                exaSearchState = .failed("Exa 搜索失败：后端出错（500），请稍后重试。")
            case .serverError(let code) where code == 504:
                exaSearchState = .failed("Exa 搜索超时（504），请检查网络后重试。")
            case .timeout:
                exaSearchState = .failed("Exa 搜索超时，请检查网络后重试。")
            case .offline:
                exaSearchState = .failed("Exa 搜索失败：无网络连接，请检查网络后重试。")
            case .badStatus(let code):
                exaSearchState = .failed("Exa 搜索失败：后端返回 HTTP \(code)。")
            default:
                exaSearchState = .failed("Exa 搜索失败：\(error.errorDescription ?? error.userFacingMessage)")
            }
        } catch {
            exaSearchState = .failed("Exa 搜索失败：\(error.userFacingMessage)")
        }
    }
}
