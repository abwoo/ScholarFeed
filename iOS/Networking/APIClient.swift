import CryptoKit
import Foundation

/// Backend client for the ScholarFeed API (`/api/v1`).
///
/// CONTRACT (2026-11-30, integration pass D — aligned, see
/// `Documentation/api.md`): the backend now mounts every router BOTH bare
/// (`/papers`, `/digests`, …) and under `/api/v1` (`Backend/api/main.py`).
/// `Paper.id` is serialised as a string — DOI when present, otherwise the
/// database id as a string — with the integer key kept as `db_id`; both
/// snake_case and camelCase keys are emitted. `GET /api/v1/digests/today`
/// and `GET /api/v1/digests/{id}` return `body_markdown` PLUS a structured
/// `papers` list and `deep_dive_paper_ids`.
/// Still open (phase 2, do not assume): `GET /api/v1/search` returns an
/// envelope with an empty `results` list (not wired to the DB yet);
/// `GET /api/v1/subscriptions` returns backend-shaped subscriptions
/// (integer ids), not the iOS `Subscription` type; there is no AI-summary
/// endpoint yet. `fetchToday()` is the only endpoint wired end-to-end so
/// far; the other calls below still target the `/api/v1` contract and will
/// fail loudly (never silently) until the backend side lands.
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

    var isConfigured: Bool { baseURL != nil }

    enum APIError: Error, LocalizedError {
        case notConfigured
        case badStatus(Int)
        case invalidResponse

        var errorDescription: String? {
            switch self {
            case .notConfigured: return "Backend is not configured. Set the base URL in Settings, or use local RSS mode."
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

    func fetchPaper(id: String) async throws -> Paper {
        try await get(path: "/api/v1/papers/\(id)")
    }

    func fetchSubscriptions() async throws -> [Subscription] {
        try await get(path: "/api/v1/subscriptions")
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
        guard (200..<300).contains(http.statusCode) else { throw APIError.badStatus(http.statusCode) }
        return try decoder.decode(T.self, from: data)
    }
}
