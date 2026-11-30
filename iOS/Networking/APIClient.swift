import CryptoKit
import Foundation

/// Backend client for the ScholarFeed API (`/api/v1`).
///
/// CONTRACT (2026-11-30, integration pass D — aligned, see
/// `Documentation/api.md`, plus B-group contract 2026-11-30): the backend
/// mounts every router BOTH bare (`/papers`, `/digests`, …) and under
/// `/api/v1` (`Backend/api/main.py`). `Paper.id` is serialised as a string
/// — DOI when present, otherwise the database id as a string — with the
/// integer key kept as `db_id`; both snake_case and camelCase keys are
/// emitted. `GET /api/v1/digests/today` and `GET /api/v1/digests/{id}`
/// return `body_markdown` PLUS a structured `papers` list and
/// `deep_dive_paper_ids`.
/// `GET /api/v1/subscriptions` returns the iOS-decodable shape: `id` is a
/// stable UUID string (uuid5 of the integer db id, kept as `db_id`), plus
/// `feedURL`, `title`, `sourceType` and `category` — decoded below via
/// `BackendSubscription` into the local `Subscription` type.
/// `GET /api/v1/papers/{id}` returns HTTP 404 for a missing paper;
/// `fetchPaper(id:)` maps that to `nil`, never to a fake paper.
/// `GET /api/v1/papers/{id}/summary` returns an extractive, abstract-only
/// summary (`PaperSummary`); it never invents content.
/// `GET /api/v1/search` is wired to the DB (Postgres FTS, LIKE fallback on
/// SQLite); only `mode=semantic` reports unavailable, never fake results.
/// `fetchToday()` is the only endpoint wired end-to-end so far; the other
/// calls below still target the `/api/v1` contract and will fail loudly
/// (never silently) until the backend side lands.
///
/// Auth (when the backend requires it) is a Bearer token stored in the
/// Keychain via KeychainHelper — never in UserDefaults, never in code.
/// No Google Scholar scraping, no paywall bypass: paywalled papers only
/// ever return an institutional-access / open-access link from the backend.
actor APIClient {
    private let baseURL: URL?
    private let session: URLSession
    private let decoder: JSONDecoder

    init(baseURLString: String, session: URLSession = .shared) {
        self.baseURL = URL(string: baseURLString).flatMap { $0.scheme != nil ? $0 : nil }
        self.session = session
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        decoder.keyDecodingStrategy = .useDefaultKeys
        self.decoder = decoder
    }

    nonisolated var isConfigured: Bool { baseURL != nil }

    enum APIError: Error, LocalizedError {
        case notConfigured
        case notFound
        case badStatus(Int)
        case invalidResponse
        case timeout
        case offline
        case unauthorized
        case rateLimited
        case serverError(Int)

        var errorDescription: String? {
            switch self {
            case .notConfigured: return "后端未配置：请在设置里填写后端地址；未配后端时可用本地 RSS 模式。"
            case .notFound: return "后端返回 404：这篇论文在后端没有入库，请检查是否已入库。"
            case .badStatus(let code): return Self.message(forStatus: code)
            case .invalidResponse: return "后端返回了无法识别的内容，请稍后重试。"
            case .timeout: return "请求超时，请检查网络后重试。"
            case .offline: return "无网络连接，请检查网络后重试。"
            case .unauthorized: return "后端返回 401：未授权，请检查后端配置，稍后重试。"
            case .rateLimited: return "请求过于频繁（429，后端限流），请稍后再试。"
            case .serverError(let code): return "后端返回 HTTP \(code)：服务器暂不可用，请稍后重试或检查网络。"
            }
        }

        /// 按状态码给中文 + 下一步。401/429/5xx 走专属 case，
        /// 其余非 2xx 仍走 `.badStatus` 共用这一句。
        static func message(forStatus code: Int) -> String {
            switch code {
            case 400: return "后端返回 400：请求无效，请检查这篇论文是否已在后端入库。"
            case 401: return "后端返回 401：未授权，请检查后端配置，稍后重试。"
            case 404: return "后端返回 404：这篇论文在后端没有入库，请检查是否已入库。"
            case 429: return "请求过于频繁（429，后端限流），请稍后再试。"
            case 500, 502, 503, 504: return "后端返回 HTTP \(code)：服务器暂不可用，请稍后重试或检查网络。"
            default: return "后端返回 HTTP \(code)，请稍后重试或检查网络。"
            }
        }

        /// 状态码 → 专属 case（401/429/5xx），其余仍为 `.badStatus`。
        static func fromStatus(_ code: Int) -> APIError {
            switch code {
            case 401: return .unauthorized
            case 429: return .rateLimited
            case 500, 502, 503, 504: return .serverError(code)
            default: return .badStatus(code)
            }
        }
    }

    // MARK: - Endpoints

    /// The backend digest id is an integer; iOS DailyDigest.id is a UUID.
    /// Map deterministically (SHA-256 of the digest id, version/variant bits
    /// set) so the same digest always maps to the same UUID on this device.
    private struct BackendDigest: Decodable {
        var id: Int
        var date: String            // "YYYY-MM-DD"
        var papers: [Paper]
        var deepDivePaperIDs: [String]

        enum CodingKeys: String, CodingKey {
            case id, date, papers
            case deepDivePaperIDs = "deep_dive_paper_ids"
        }

        static func uuid(forDigestID digestID: Int) -> UUID {
            let digest = SHA256.hash(data: Data("scholarfeed-digest-\(digestID)".utf8))
            var bytes = Array(digest.prefix(16))
            bytes[6] = (bytes[6] & 0x0F) | 0x50
            bytes[8] = (bytes[8] & 0x3F) | 0x80
            return UUID(uuid: (bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7], bytes[8], bytes[9], bytes[10], bytes[11], bytes[12], bytes[13], bytes[14], bytes[15]))
        }

        static var dateFormatter: DateFormatter {
            let f = DateFormatter()
            f.dateFormat = "yyyy-MM-dd"
            f.locale = Locale(identifier: "en_US_POSIX")
            f.timeZone = TimeZone(identifier: "Asia/Shanghai")
            return f
        }
    }

    func fetchToday() async throws -> DailyDigest {
        let dto: BackendDigest = try await get(path: "/api/v1/digests/today")
        let date = BackendDigest.dateFormatter.date(from: dto.date) ?? Date()
        return DailyDigest(id: BackendDigest.uuid(forDigestID: dto.id), date: date, papers: dto.papers, deepDivePaperIDs: dto.deepDivePaperIDs)
    }

    func searchPapers(query: String) async throws -> [Paper] {
        try await get(path: "/api/v1/search", queryItems: [URLQueryItem(name: "q", value: query)])
    }

    func fetchPaper(id: String) async throws -> Paper? {
        // Missing paper -> HTTP 404 -> nil, never a decoded error payload.
        do {
            return try await get(path: "/api/v1/papers/\(id)")
        } catch APIError.notFound {
            return nil
        }
    }

    func fetchPaperSummary(id: String) async throws -> PaperSummary? {
        // Same 404 -> nil contract as fetchPaper. The id is interpolated
        // raw (not percent-encoded): a DOI contains slashes and the
        // backend's /{paper_id:path}/summary route expects them raw.
        do {
            return try await get(path: "/api/v1/papers/\(id)/summary")
        } catch APIError.notFound {
            return nil
        }
    }

    // MARK: - Full text / figures / paper Q&A (2026-11-30, Reader 第一档)
    //
    // Backend contract — ALIGNED with the other lane's in-progress
    // backend (read, not modified): `Backend/api/routers/fulltext.py`
    // and `Backend/api/routers/ai.py` (`/ask`, AskResponse).
    // - GET  /api/v1/papers/{id}/full-text
    //   -> {paper_id, db_id, status: "full_text" | "abstract_only",
    //       source: rss_content | arxiv_html | europe_pmc | pdf | exa,
    //       text, text_chars, has_html, figures_count, reason, from_cache,
    //       fetched_at}. NOTE: there is NO `has_full_text` field — the
    //   signal is `status` (and `text` being non-null); `reason` is ""
    //   (not null) when there is none. FullTextResponse decodes all
    //   three tolerantly.
    // - POST /api/v1/papers/{id}/fetch-full-text  {allow_exa: true}
    //   -> same payload (forced re-fetch). Exa not connected -> HTTP
    //   502 with a Chinese reason; the Reader maps 502 to the setup
    //   hint instead of a bare status code.
    // - GET  /api/v1/papers/{id}/figures
    //   -> {paper_id, db_id, source, status,
    //       figures: [{type: "image" | "table", caption, url}],
    //       note}. NOTE: `type` is "image", not "figure" — PaperFigure
    //   maps both to “图” so either spelling renders correctly.
    // - POST /api/v1/ai/ask  {paper_id, question}
    //   -> {paper_id, answer, quotes, basis: "abstract" | "full_text",
    //       model}. Unanswerable -> `answer` is EXACTLY “这篇论文里没提到”
    //   (NOT_MENTIONED, Backend/intelligence/ai_client.py:50), quotes [].
    //   There is NO "not_found" basis. Errors: 400 = empty question /
    //   paper not resolvable, 503 = backend AI not configured,
    //   429 = rate-limited, 504 = timeout, other AI failures = 502.
    // - POST /api/v1/plugins/exa/search  {query}
    //   -> {results: [{title, url, text}]} — ASSUMED ONLY. This route
    //   still does NOT exist in the backend (routers/plugins.py is
    //   CRUD-only, verified again 2026-11-30); the call returns 404
    //   and the Reader says so in Chinese instead of inventing
    //   results. The id is interpolated raw, like fetchPaperSummary:
    //   a DOI contains slashes and the backend's /{paper_id:path}/
    //   routes expect them raw.

    func fetchFullText(id: String) async throws -> FullTextResponse? {
        do {
            return try await get(path: "/api/v1/papers/\(id)/full-text")
        } catch APIError.notFound {
            return nil
        }
    }

    /// Forced re-fetch of the full text, via Exa when `allow_exa` is
    /// true. The iOS Exa key is NOT sent in this request: per the
    /// contract the body carries only `allow_exa`, so the backend is
    /// expected to use its own environment key (EXA_API_KEY) or the
    /// key stored via the plugins API. If the backend lane instead
    /// needs the device key, the contract needs a new field — keys
    /// are never smuggled in silently. Exa not connected on the
    /// backend side surfaces as HTTP 502 (see the Reader's mapping).
    func fetchFullTextViaExa(id: String) async throws -> FullTextResponse? {
        struct FetchRequest: Encodable {
            var allowExa: Bool

            enum CodingKeys: String, CodingKey {
                case allowExa = "allow_exa"
            }
        }
        do {
            return try await post(path: "/api/v1/papers/\(id)/fetch-full-text",
                                  body: FetchRequest(allowExa: true))
        } catch APIError.notFound {
            return nil
        }
    }

    func fetchFigures(id: String) async throws -> PaperFiguresResponse? {
        do {
            return try await get(path: "/api/v1/papers/\(id)/figures")
        } catch APIError.notFound {
            return nil
        }
    }

    /// Ask one question about this paper only. The backend answers
    /// from this paper (or says it is not mentioned); it never answers
    /// from general knowledge. `basis` is "full_text" | "abstract" |
    /// "not_found" per the contract; the Reader maps an empty answer
    /// or "not_found" to “这篇论文里没提到”.
    func askPaper(id: String, question: String) async throws -> PaperAnswer {
        struct AskRequest: Encodable {
            var paperID: String
            var question: String

            enum CodingKeys: String, CodingKey {
                case paperID = "paper_id"
                case question
            }
        }
        return try await post(path: "/api/v1/ai/ask",
                              body: AskRequest(paperID: id, question: question))
    }

    /// Citations for one paper (2026-11-30, second tier): references
    /// (what this paper cited) and cited-by (who cited it). The
    /// backend returns `status` "ok" | "not_verified" |
    /// "source_unavailable" with a Chinese reason; a missing paper is
    /// nil, never an invented empty list.
    func fetchReferences(id: String) async throws -> CitationListResponse? {
        do {
            return try await get(path: "/api/v1/papers/\(id)/references")
        } catch APIError.notFound {
            return nil
        }
    }

    func fetchCitedBy(id: String) async throws -> CitationListResponse? {
        do {
            return try await get(path: "/api/v1/papers/\(id)/cited_by")
        } catch APIError.notFound {
            return nil
        }
    }

    /// Cross-paper comparison (2026-11-30, second tier): 2–5 papers,
    /// one table with five columns. Every cell carries its source
    /// quotes; a cell with no source says “未提及” on the backend.
    func comparePapers(ids: [String]) async throws -> PaperComparison {
        struct CompareRequest: Encodable {
            var paperIDs: [String]
            enum CodingKeys: String, CodingKey { case paperIDs = "paper_ids" }
        }
        return try await post(path: "/api/v1/ai/compare",
                              body: CompareRequest(paperIDs: ids))
    }

    /// Related-full-text search via the backend Exa plugin route.
    /// GAP (2026-11-30, verified against Backend/api/routers/plugins.py
    /// in the live working tree): no such route exists yet — the plugins
    /// router is CRUD-only and the Exa search lives only as a Python
    /// function (`Backend/plugins/exa.py::search`). There is also no iOS
    /// Exa client and no direct Exa call anywhere in the app, so no
    /// second direct-connection client was written either (the task
    /// forbids inventing one). This method targets the conventional
    /// route so the Reader entry works the moment the backend lane adds
    /// it; until then the call fails with 404 and the Reader says so in
    /// Chinese instead of showing invented results.
    func searchExaRelated(query: String) async throws -> ExaSearchResponse {
        struct SearchRequest: Encodable {
            var query: String
        }
        return try await post(path: "/api/v1/plugins/exa/search",
                              body: SearchRequest(query: query))
    }

    func fetchSubscriptions() async throws -> [Subscription] {
        let dtos: [BackendSubscription] = try await get(path: "/api/v1/subscriptions")
        return dtos.map(\.subscription)
    }

    /// Bidirectional subscription sync (2026-11-30, C group):
    /// POST /api/v1/subscriptions/sync with the client's local changes
    /// and its last-sync watermark; the server applies last-writer-wins
    /// on `updated_at`, reports losers in `rejected`, and returns every
    /// remote change (including tombstones) newer than `since`. The
    /// caller (Store) applies the returned changes locally; a throw
    /// here (offline, bad status) means nothing was applied anywhere
    /// and local data is untouched — the caller surfaces the error and
    /// retries on the next refresh.
    func syncSubscriptions(changes: [SubscriptionSyncChange], since: Date?) async throws -> SubscriptionSyncResult {
        struct Request: Encodable {
            var changes: [SubscriptionSyncChange]
            var since: String?
        }
        let sinceString = since.map { ISO8601DateFormatter().string(from: $0) }
        return try await post(path: "/api/v1/subscriptions/sync",
                              body: Request(changes: changes, since: sinceString))
    }

    // MARK: - Transport

    private func get<T: Decodable>(path: String, queryItems: [URLQueryItem] = []) async throws -> T {
        guard let baseURL else { throw APIError.notConfigured }
        var components = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)
        components?.queryItems = queryItems.isEmpty ? nil : queryItems
        guard let url = components?.url else { throw APIError.invalidResponse }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        // Per-call timeout: the shared session's 60s default, hit by a
        // stalled backend on both the sync and the digest call, could
        // leave a refresh spinning for two minutes with no feedback.
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token = KeychainHelper.shared.read(service: "scholarfeed-backend-token") {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch let urlError as URLError {
            // 先分超时 / 断网 / 其他网络错误（与 AIClient 同款分流），
            // 再按状态码分：调用方按 case 给中文 + 下一步，不用再猜。
            switch urlError.code {
            case .timedOut: throw APIError.timeout
            case .notConnectedToInternet: throw APIError.offline
            default: throw APIError.invalidResponse
            }
        }
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if http.statusCode == 404 { throw APIError.notFound }
        guard (200..<300).contains(http.statusCode) else { throw APIError.fromStatus(http.statusCode) }
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.invalidResponse
        }
    }

    /// POST with a JSON body (sync only, for now). Same auth, status and
    /// decode rules as `get`: 404 maps to `.notFound`, any other
    /// non-2xx to `.badStatus`, and the body is decoded with the shared
    /// ISO-8601 decoder. Dates in the request body are encoded ISO-8601
    /// so the backend's `fromisoformat` parse accepts them.
    private func post<T: Decodable, B: Encodable>(path: String, body: B) async throws -> T {
        guard let baseURL else { throw APIError.notConfigured }
        var components = URLComponents(url: baseURL.appendingPathComponent(path), resolvingAgainstBaseURL: false)
        guard let url = components?.url else { throw APIError.invalidResponse }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = KeychainHelper.shared.read(service: "scholarfeed-backend-token") {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        request.httpBody = try encoder.encode(body)
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch let urlError as URLError {
            switch urlError.code {
            case .timedOut: throw APIError.timeout
            case .notConnectedToInternet: throw APIError.offline
            default: throw APIError.invalidResponse
            }
        }
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if http.statusCode == 404 { throw APIError.notFound }
        guard (200..<300).contains(http.statusCode) else { throw APIError.fromStatus(http.statusCode) }
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.invalidResponse
        }
    }
}

// MARK: - Backend subscription DTO
//
// The backend returns `id` as a UUID string (uuid5 of its integer db id),
// `title` (with legacy `name` as fallback), `feedURL`, `sourceType` as a
// lowercase backend string (e.g. "rss", "pubmed", "europe_pmc") and
// `category`. This DTO decodes that shape and maps it onto the local
// `Subscription` type; unknown backend source types fall back to `.rss`
// rather than failing the whole list decode.
//
// Sync fields (2026-11-30, C group): `updatedAt` / `deletedAt` /
// `isDeleted` / `clientUUID` / `websiteURL` / `updateFrequency` /
// `enabled` are decoded when present (plain list responses carry them
// too since the backend emits them everywhere) and used by Store's
// pull path; they are optional so an older backend that omits them
// still decodes. Internal, not private: Store reads them.
struct BackendSubscription: Decodable {
    var id: UUID
    var title: String
    var feedURL: URL?
    var sourceType: SourceType
    var category: String?
    var websiteURL: URL?
    var updateFrequency: UpdateFrequency
    var isPaused: Bool
    var updatedAt: Date?
    var deletedAt: Date?
    var isDeleted: Bool
    var clientUUID: UUID?

    enum CodingKeys: String, CodingKey {
        case id, title, name, feedURL, feedUrl, sourceType, category
        case websiteURL, websiteUrl, updateFrequency, enabled
        case updatedAt, deletedAt, isDeleted, clientUUID, client_uuid
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(UUID.self, forKey: .id)
        let rawTitle = try container.decodeIfPresent(String.self, forKey: .title)
            ?? container.decodeIfPresent(String.self, forKey: .name)
            ?? ""
        let feedURLString = try container.decodeIfPresent(String.self, forKey: .feedURL)
            ?? container.decodeIfPresent(String.self, forKey: .feedUrl)
        feedURL = feedURLString.flatMap(SafeURL.url(from:))
        // 空标题不留白行：先用订阅地址的 host，仍没有才写“未命名订阅”。
        title = rawTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? (feedURL?.host ?? "未命名订阅") : rawTitle
        let rawType = try container.decodeIfPresent(String.self, forKey: .sourceType) ?? "rss"
        sourceType = Self.sourceType(fromBackend: rawType)
        category = try container.decodeIfPresent(String.self, forKey: .category)
        let websiteURLString = try container.decodeIfPresent(String.self, forKey: .websiteURL)
            ?? container.decodeIfPresent(String.self, forKey: .websiteUrl)
        websiteURL = websiteURLString.flatMap(SafeURL.url(from:))
        updateFrequency = UpdateFrequency.fromBackend(
            try container.decodeIfPresent(String.self, forKey: .updateFrequency))
        // Backend `enabled` false means paused on iOS; absent means active.
        let enabled = try container.decodeIfPresent(Bool.self, forKey: .enabled)
        isPaused = !(enabled ?? true)
        updatedAt = try container.decodeIfPresent(Date.self, forKey: .updatedAt)
        deletedAt = try container.decodeIfPresent(Date.self, forKey: .deletedAt)
        isDeleted = try container.decodeIfPresent(Bool.self, forKey: .isDeleted) ?? (deletedAt != nil)
        clientUUID = try container.decodeIfPresent(UUID.self, forKey: .clientUUID)
            ?? container.decodeIfPresent(UUID.self, forKey: .client_uuid)
    }

    var subscription: Subscription {
        Subscription(id: id, title: title, feedURL: feedURL, sourceType: sourceType,
                     updateFrequency: updateFrequency, isPaused: isPaused)
    }

    static func sourceType(fromBackend raw: String) -> SourceType {
        switch raw.lowercased() {
        case "rss": return .rss
        case "atom": return .atom
        case "json_feed", "jsonfeed": return .jsonFeed
        case "pubmed": return .pubMed
        case "arxiv": return .arxiv
        case "biorxiv", "medrxiv": return .preprint
        case "crossref": return .crossref
        case "europe_pmc", "europepmc": return .europePMC
        case "scopus": return .scopus
        case "toc": return .toc
        case "google_scholar", "googlescholar": return .googleScholar
        default: return .rss
        }
    }
}

// MARK: - Subscription sync DTOs (2026-11-30, C group)

/// One local subscription change pushed to POST /subscriptions/sync.
/// `id` is the local UUID (the server stores it as `client_uuid` and
/// resolves later changes by it). `updateFrequency` is the backend slug
/// ("hourly" / "daily" / "alternate_days" / "weekly" / "manual"), not
/// the iOS display string. A deletion carries `isDeleted` (and
/// `deletedAt`) with the last-known content fields left nil.
struct SubscriptionSyncChange: Encodable {
    var id: UUID
    var title: String?
    var feedURL: String?
    var websiteURL: String?
    var updateFrequency: String?
    var enabled: Bool?
    var category: String?
    var updatedAt: Date
    var deletedAt: Date?
    var isDeleted: Bool
}

/// POST /subscriptions/sync response. `applied` / `rejected` are client
/// UUIDs; a rejected change lost last-writer-wins and its winning
/// remote version is in `changes`. `changes` are the remote rows newer
/// than the client's `since` watermark (tombstones included).
/// `serverTime` is the server clock the client stores as its new
/// watermark — never the client's own clock, so a skewed device clock
/// cannot make the next pull miss remote rows.
struct SubscriptionSyncResult: Decodable {
    var applied: [String]
    var rejected: [RejectedChange]
    var changes: [BackendSubscription]
    var idMap: [String: String]
    var serverTime: Date?

    struct RejectedChange: Decodable {
        var id: String
        var reason: String
    }

    enum CodingKeys: String, CodingKey {
        case applied, rejected, changes
        case idMap = "id_map"
        case serverTime = "server_time"
    }
}

// MARK: - Full text / figures / paper Q&A DTOs (2026-11-30, Reader 第一档)
//
// Decoding is deliberately lenient on optional fields (decodeIfPresent
// with honest defaults): the backend lane is still building these
// endpoints, and a missing optional field must degrade to “没有 / 没
// 提到” rather than failing the whole decode. Required facts are never
// defaulted into existence: a missing `text` stays nil, a missing
// `answer` stays empty (and the Reader renders that as “这篇论文里
// 没提到”).

/// GET /papers/{id}/full-text and POST /papers/{id}/fetch-full-text.
/// Real backend payload (`Backend/api/routers/fulltext.py`):
/// `{paper_id, db_id, status, source, text, text_chars, has_html,
/// figures_count, reason, from_cache, fetched_at}`. `status` is
/// "full_text" | "abstract_only" — there is NO `has_full_text` field
/// (one is still accepted if a backend ever sends it). `text` is nil
/// when abstract-only, never the abstract relabelled as full text.
/// `reason` is "" (not null) when there is none, and `source` is a
/// slug (rss_content | arxiv_html | europe_pmc | pdf | exa).
struct FullTextResponse: Decodable {
    var paperID: String
    var status: String?
    var source: String?
    var text: String?
    var hasFullText: Bool
    var reason: String?

    /// Human-readable source: backend slugs mapped, anything else
    /// shown as-is, nil when the backend sent none.
    var sourceLabel: String? {
        guard let source, !source.isEmpty else { return nil }
        switch source {
        case "rss_content": return "RSS 全文"
        case "arxiv_html": return "arXiv HTML"
        case "europe_pmc": return "Europe PMC"
        case "pdf": return "PDF"
        case "exa": return "Exa"
        default: return source
        }
    }

    enum CodingKeys: String, CodingKey {
        case paperID = "paper_id"
        case status, source, text
        case hasFullText = "has_full_text"
        case reason
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        paperID = try container.decodeIfPresent(String.self, forKey: .paperID) ?? ""
        status = try container.decodeIfPresent(String.self, forKey: .status)
        source = try container.decodeIfPresent(String.self, forKey: .source)
        text = try container.decodeIfPresent(String.self, forKey: .text)
        let rawReason = try container.decodeIfPresent(String.self, forKey: .reason)
        reason = (rawReason ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? nil : rawReason
        let textPresent = !(text ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        hasFullText = try container.decodeIfPresent(Bool.self, forKey: .hasFullText)
            ?? (status == "full_text" ? true : (status == "abstract_only" ? false : textPresent))
    }
}

/// GET /papers/{id}/figures: `{figures: [{type, caption, url}]}`
/// (plus `paper_id`, `source`, `status`, `note` at the top level).
/// Real backend type (`Backend/ingestion/fulltext.py::extract_figures`)
/// is "image" | "table" — "figure" is accepted too, so either
/// spelling renders as “图”. `url` is nil for a table with no
/// standalone image — the Reader then shows the caption and says
/// there is no separate image, and never invents one.
struct PaperFigure: Decodable, Identifiable, Hashable {
    var type: String
    var caption: String
    var url: String?

    var id: String { "\(type)|\(caption)|\(url ?? "")" }

    var typeLabel: String {
        switch type.lowercased() {
        case "figure", "image": return "图"
        case "table": return "表"
        default: return "图表"
        }
    }

    var imageURL: URL? {
        guard let url, !url.isEmpty else { return nil }
        return SafeURL.url(from: url)
    }
}

struct PaperFiguresResponse: Decodable {
    var figures: [PaperFigure]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        figures = try container.decodeIfPresent([PaperFigure].self, forKey: .figures) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case figures
    }
}

/// POST /ai/ask: `{paper_id, answer, quotes, basis, model}`
/// (real AskResponse, `Backend/api/routers/ai.py`). `basis` is
/// "abstract" | "full_text" only. Unanswerable -> `answer` is exactly
/// “这篇论文里没提到” (NOT_MENTIONED) with quotes [] — `isNotFound`
/// matches that exact string (plus an empty answer, for safety), and
/// the Reader renders exactly that sentence — never a paraphrase of
/// nothing.
struct PaperAnswer: Decodable {
    var answer: String
    var quotes: [String]
    var basis: String
    var model: String

    /// The backend's exact not-mentioned sentence.
    static let notMentioned = "这篇论文里没提到"

    var isNotFound: Bool {
        let clean = answer.trimmingCharacters(in: .whitespacesAndNewlines)
        return clean.isEmpty || clean == Self.notMentioned
    }

    var basisLabel: String {
        switch basis {
        case "full_text": return "全文"
        case "abstract": return "摘要"
        default: return basis.isEmpty ? "未知" : basis
        }
    }

    enum CodingKeys: String, CodingKey {
        case answer, quotes, basis, model
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        answer = try container.decodeIfPresent(String.self, forKey: .answer) ?? ""
        quotes = try container.decodeIfPresent([String].self, forKey: .quotes) ?? []
        basis = try container.decodeIfPresent(String.self, forKey: .basis) ?? ""
        model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
    }
}

/// POST /plugins/exa/search: `{results: [{title, url, text}]}`.
/// Assumed shape only — the route does not exist in the backend yet
/// (see `searchExaRelated`), so this shape is the convention the
/// backend lane should match; a missing field degrades to an empty
/// string, never to an invented title or link.
struct ExaSearchResult: Decodable, Identifiable, Hashable {
    var title: String
    var url: String
    var text: String?

    var id: String { url }

    var linkURL: URL? { SafeURL.url(from: url) }

    enum CodingKeys: String, CodingKey {
        case title, url, text
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
        url = try container.decodeIfPresent(String.self, forKey: .url) ?? ""
        text = try container.decodeIfPresent(String.self, forKey: .text)
    }
}

struct ExaSearchResponse: Decodable {
    var results: [ExaSearchResult]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        results = try container.decodeIfPresent([ExaSearchResult].self, forKey: .results) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case results
    }
}
