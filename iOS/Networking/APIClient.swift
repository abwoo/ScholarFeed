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

        var errorDescription: String? {
            switch self {
            case .notConfigured: return "Backend is not configured. Set the base URL in Settings, or use local RSS mode."
            case .notFound: return "Backend returned 404: the requested paper does not exist."
            case .badStatus(let code): return "Backend returned HTTP \(code)."
            case .invalidResponse: return "Backend returned an unreadable response."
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
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token = KeychainHelper.shared.read(service: "scholarfeed-backend-token") {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if http.statusCode == 404 { throw APIError.notFound }
        guard (200..<300).contains(http.statusCode) else { throw APIError.badStatus(http.statusCode) }
        return try decoder.decode(T.self, from: data)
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
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = KeychainHelper.shared.read(service: "scholarfeed-backend-token") {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        request.httpBody = try encoder.encode(body)
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        if http.statusCode == 404 { throw APIError.notFound }
        guard (200..<300).contains(http.statusCode) else { throw APIError.badStatus(http.statusCode) }
        return try decoder.decode(T.self, from: data)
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
        title = try container.decodeIfPresent(String.self, forKey: .title)
            ?? container.decodeIfPresent(String.self, forKey: .name)
            ?? ""
        let feedURLString = try container.decodeIfPresent(String.self, forKey: .feedURL)
            ?? container.decodeIfPresent(String.self, forKey: .feedUrl)
        feedURL = feedURLString.flatMap(URL.init(string:))
        let rawType = try container.decodeIfPresent(String.self, forKey: .sourceType) ?? "rss"
        sourceType = Self.sourceType(fromBackend: rawType)
        category = try container.decodeIfPresent(String.self, forKey: .category)
        let websiteURLString = try container.decodeIfPresent(String.self, forKey: .websiteURL)
            ?? container.decodeIfPresent(String.self, forKey: .websiteUrl)
        websiteURL = websiteURLString.flatMap(URL.init(string:))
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
