import SwiftData
import SwiftUI

/// Zotero two-way sync page (Group B, 2026-11-30), reached from Library.
///
/// - Status: GET /api/v1/plugins/zotero/status (200 always; the body
///   says connected or not). Not connected → a Chinese reason + a link
///   to Settings → 插件 → Zotero, where the Key and user ID live.
/// - Pull: POST /api/v1/plugins/zotero/pull. Fetched entries are
///   written into the Library as saved papers with source "Zotero"
///   (via `Store.upsertPapers` + `AppState.toggleSaved`, so they show
///   up in Library → 收藏 immediately and survive relaunch).
/// - Push: POST /api/v1/plugins/zotero/push with the papers the user
///   ticked in the list below (title / authors / year / DOI / URL /
///   abstract). The backend sends notes as a Zotero note item parented
///   to the paper; this page sends no per-paper note (Reader notes are
///   exported to Obsidian instead — see ObsidianExportSheet).
/// - Conflicts: the pull sends the local saved papers along, and the
///   backend answers with a `conflicts` list. Last-writer-wins on
///   `updated_at`; each conflict names its winner ("本地" / "Zotero")
///   and both stamps. Nothing is silently overwritten on either side:
///   the pull only ADDS remote papers to the Library, it never deletes
///   or rewrites a local paper that lost.
///
/// Networking lives in `ZoteroSyncService` in this file (not in
/// `APIClient.swift` — that file belongs to the shared handoff; see
/// the report for the exact `APIClient` methods to move these calls
/// into). No Key ever travels in these requests: the backend reads its
/// own environment / process-memory key.
struct ZoteroSyncView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @AppStorage("scholarfeed.backendBaseURL") private var backendBaseURL = ""

    @State private var status: ZoteroStatusResponse?
    @State private var isCheckingStatus = false
    @State private var statusError: String?
    @State private var pulledItems: [ZoteroSyncItem] = []
    @State private var didPull = false
    @State private var conflicts: [ZoteroConflict] = []
    @State private var selectedPaperIDs: Set<String> = []
    @State private var isPulling = false
    @State private var isPushing = false
    @State private var message: String?
    @State private var lastSync: Date?

    private static let lastSyncKey = "scholarfeed.zotero.lastSync"

    private var service: ZoteroSyncService {
        ZoteroSyncService(baseURLString: backendBaseURL)
    }

    /// Pull/push need a configured backend AND a connected Zotero;
    /// without either the buttons stay disabled and the reason is
    /// written out below them (the settings link is reused from the
    /// status section above).
    private var isSyncUnavailable: Bool {
        backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || status?.connected != true
    }

    private var syncUnavailableReason: String? {
        if backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return "未配置后端地址：请先在设置里填写后端地址。"
        }
        if status?.connected == false {
            return "Zotero 未连接：请先去设置 → 插件 → Zotero 接 Key。"
        }
        return nil
    }

    var body: some View {
        List {
            Section("连接状态") {
                if isCheckingStatus {
                    ProgressView("正在检查连接状态…").font(.caption)
                } else if let status {
                    Label(status.connected ? "已连接" : "未连接",
                          systemImage: status.connected ? "checkmark.circle.fill" : "exclamationmark.circle")
                        .foregroundStyle(status.connected ? .green : .orange)
                    Text(status.reason)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else if let statusError {
                    Text(statusError)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Button("重试") { Task { await refreshStatus() } }
                        .buttonStyle(.bordered)
                } else {
                    Text("正在检查连接状态…").font(.caption).foregroundStyle(.secondary)
                }
                if status?.connected == false {
                    NavigationLink("去设置 → 插件 → Zotero 接 Key") {
                        PluginListView()
                    }
                }
            }

            Section("同步") {
                if let lastSync {
                    Text("最近同步：\(SFDateFormatting.relativeTimestamp(lastSync))")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text("尚未同步过。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Button("从 Zotero 拉回") { Task { await pull() } }
                    .disabled(isPulling || isPushing || isSyncUnavailable)
                Button("推送选中的论文到 Zotero") { Task { await push() } }
                    .disabled(isPulling || isPushing || selectedPaperIDs.isEmpty || isSyncUnavailable)
                if let syncUnavailableReason {
                    Text(syncUnavailableReason)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if isPulling { ProgressView("正在拉回…").font(.caption) }
                if isPushing { ProgressView("正在推送…").font(.caption) }
                if let message {
                    Text(message).font(.caption).foregroundStyle(.secondary)
                }
            }

            if !conflicts.isEmpty {
                Section("同步冲突（以更新的一方为准）") {
                    ForEach(conflicts) { conflict in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(conflict.title).font(.subheadline.weight(.semibold))
                            Text("本地：\(conflict.localUpdatedAt.isEmpty ? "未知时间" : SFDateFormatting.displayString(for: conflict.localUpdatedAt))")
                                .font(.caption).foregroundStyle(.secondary)
                            Text("Zotero：\(conflict.remoteUpdatedAt.isEmpty ? "未知时间" : SFDateFormatting.displayString(for: conflict.remoteUpdatedAt))")
                                .font(.caption).foregroundStyle(.secondary)
                            Text("以\(conflict.newerSide)为准（更新）")
                                .font(.caption).foregroundStyle(.orange)
                        }
                    }
                }
            }

            if didPull {
                Section("从 Zotero 拉回的条目（已写入 Library，来源 Zotero）") {
                    if pulledItems.isEmpty {
                        Text("已拉回 0 篇，无新条目。")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(pulledItems) { item in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.title).font(.subheadline)
                                Text(([item.authorSummary, item.year.map(String.init)].compactMap { $0 }.joined(separator: " · ")))
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }

            Section("推送：选择本地收藏的论文") {
                if appState.savedPapers.isEmpty {
                    Text("收藏里暂无论文：先在 Reader 里收藏几篇，再回来推送。")
                        .font(.caption).foregroundStyle(.secondary)
                }
                ForEach(appState.savedPapers) { paper in
                    Button {
                        if selectedPaperIDs.contains(paper.id) {
                            selectedPaperIDs.remove(paper.id)
                        } else {
                            selectedPaperIDs.insert(paper.id)
                        }
                    } label: {
                        HStack {
                            Image(systemName: selectedPaperIDs.contains(paper.id)
                                  ? "checkmark.circle.fill" : "circle")
                            VStack(alignment: .leading, spacing: 2) {
                                Text(paper.title).font(.subheadline)
                                Text(paper.authorSummary).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                        }
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .navigationTitle("Zotero 同步")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            lastSync = UserDefaults.standard.object(forKey: Self.lastSyncKey) as? Date
            Task { await refreshStatus() }
        }
    }

    // MARK: - Actions

    private func refreshStatus() async {
        isCheckingStatus = true
        statusError = nil
        defer { isCheckingStatus = false }
        do {
            status = try await service.status()
        } catch {
            status = nil
            statusError = (error as? LocalizedError)?.errorDescription ?? error.userFacingMessage
            message = statusError
        }
    }

    /// Pull remote entries, then write them into the Library. Local
    /// saved papers are sent along so the backend can report conflicts;
    /// a losing local paper is NOT overwritten — the conflict list
    /// above is the whole story until the user decides.
    private func pull() async {
        isPulling = true
        message = nil
        defer { isPulling = false }
        do {
            let local = appState.savedPapers.map { ZoteroSyncItem(localPaper: $0) }
            let response = try await service.pull(localItems: local)
            pulledItems = response.items
            conflicts = response.conflicts
            didPull = true
            let papers = response.items.map { $0.toPaper() }
            // Refresh metadata for papers already in the store, then
            // save the genuinely new ones (toggleSaved keeps the
            // in-memory list and the store in agreement).
            Store.upsertPapers(papers, in: modelContext)
            for paper in papers where !appState.isSaved(paper) {
                appState.toggleSaved(paper)
            }
            let now = Date()
            lastSync = now
            UserDefaults.standard.set(now, forKey: Self.lastSyncKey)
            if papers.isEmpty {
                message = "已拉回 0 篇，无新条目。"
            } else if conflicts.isEmpty {
                message = "已拉回 \(papers.count) 篇，写入 Library（来源 Zotero），无冲突。"
            } else {
                message = "已拉回 \(papers.count) 篇，写入 Library；有 \(conflicts.count) 个冲突，以更新的一方为准，见上方冲突列表。"
            }
            await refreshStatus()
        } catch {
            message = (error as? LocalizedError)?.errorDescription ?? error.userFacingMessage
        }
    }

    private func push() async {
        isPushing = true
        message = nil
        defer { isPushing = false }
        let papers = appState.savedPapers.filter { selectedPaperIDs.contains($0.id) }
        guard !papers.isEmpty else {
            message = "推送失败：未选中任何论文。"
            return
        }
        do {
            let result = try await service.push(papers: papers.map { ZoteroPushPaper(paper: $0) })
            if result.failedKeys.isEmpty {
                message = "已推送 \(result.pushed) 篇到 Zotero 文库。"
            } else {
                message = "已推送 \(result.pushed) 篇，\(result.failedKeys.count) 篇失败：\(result.failedKeys.joined(separator: "、"))。"
            }
        } catch {
            message = (error as? LocalizedError)?.errorDescription ?? error.userFacingMessage
        }
    }
}

// MARK: - Wire shapes (backend contract, Backend/api/routers/zotero_sync.py)

/// One Zotero library entry, both directions: the pull response decodes
/// into this, and the local saved papers encode into it for conflict
/// detection. `authors` are display-name strings; `updated_at` is the
/// raw Zotero dateModified string ("" / nil when unknown).
struct ZoteroSyncItem: Codable, Identifiable, Hashable {
    var title: String
    var authors: [String]
    var year: Int?
    var doi: String?
    var url: String?
    var key: String?
    var updatedAt: String?
    var collection: String?

    var id: String {
        if let doi, !doi.isEmpty { return doi }
        return key ?? title
    }

    var authorSummary: String {
        guard let first = authors.first else { return "" }
        return authors.count == 1 ? first : "\(first) et al."
    }

    enum CodingKeys: String, CodingKey {
        case title, authors, year, doi, url, key, collection
        case updatedAt = "updated_at"
    }

    init(title: String, authors: [String], year: Int? = nil, doi: String? = nil,
         url: String? = nil, key: String? = nil, updatedAt: String? = nil,
         collection: String? = nil) {
        self.title = title
        self.authors = authors
        self.year = year
        self.doi = doi
        self.url = url
        self.key = key
        self.updatedAt = updatedAt
        self.collection = collection
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
        authors = try container.decodeIfPresent([String].self, forKey: .authors) ?? []
        year = try container.decodeIfPresent(Int.self, forKey: .year)
        doi = try container.decodeIfPresent(String.self, forKey: .doi)
        url = try container.decodeIfPresent(String.self, forKey: .url)
        key = try container.decodeIfPresent(String.self, forKey: .key)
        updatedAt = try container.decodeIfPresent(String.self, forKey: .updatedAt)
        collection = try container.decodeIfPresent(String.self, forKey: .collection)
    }

    /// Local paper → conflict-detection shape. The stamp is the
    /// published date (the local copy has no finer edit stamp); a paper
    /// with no date sends no stamp and therefore never conflicts.
    init(localPaper paper: Paper) {
        self.title = paper.title
        self.authors = paper.authors.map(\.displayName)
        self.year = paper.publishedAt.map { Calendar.current.component(.year, from: $0) }
        self.doi = paper.doi
        self.url = paper.pdfUrl?.absoluteString
        self.key = nil
        self.updatedAt = paper.publishedAt.map { ISO8601DateFormatter().string(from: $0) }
        self.collection = nil
    }

    /// Remote entry → local Paper. Only the year is known (Zotero sends
    /// a year, not a full date), so `publishedAt` stays nil rather than
    /// inventing a 1 月 1 日. The source string marks the origin.
    func toPaper() -> Paper {
        let paperID: String
        if let doi, !doi.isEmpty {
            paperID = doi
        } else {
            paperID = "zotero-\(key ?? UUID().uuidString)"
        }
        return Paper(id: paperID,
              title: title,
              authors: authors.map { Author(givenName: nil, familyName: $0, affiliation: nil, orcid: nil) },
              doi: doi?.isEmpty == true ? nil : doi,
              pmid: nil, arxivId: nil, journal: nil, publishedAt: nil,
              abstract: nil, keywords: [], source: "Zotero",
              sourceType: .rss, openAccess: false,
              pdfUrl: url.flatMap(URL.init(string:)), versions: [])
    }
}

struct ZoteroConflict: Decodable, Identifiable, Hashable {
    var key: String
    var title: String
    var doi: String
    var localUpdatedAt: String
    var remoteUpdatedAt: String
    var winner: String
    var newerSide: String

    var id: String { key }

    enum CodingKeys: String, CodingKey {
        case key, title, doi, winner
        case localUpdatedAt = "local_updated_at"
        case remoteUpdatedAt = "remote_updated_at"
        case newerSide = "newer_side"
    }
}

struct ZoteroPullResponse: Decodable {
    var items: [ZoteroSyncItem]
    var count: Int
    var conflicts: [ZoteroConflict]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        items = try container.decodeIfPresent([ZoteroSyncItem].self, forKey: .items) ?? []
        count = try container.decodeIfPresent(Int.self, forKey: .count) ?? items.count
        conflicts = try container.decodeIfPresent([ZoteroConflict].self, forKey: .conflicts) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case items, count, conflicts
    }
}

struct ZoteroStatusResponse: Decodable {
    var connected: Bool
    var hasKey: Bool
    var userIDConfigured: Bool
    var reason: String

    enum CodingKeys: String, CodingKey {
        case connected, reason
        case hasKey = "has_key"
        case userIDConfigured = "user_id_configured"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        connected = try container.decodeIfPresent(Bool.self, forKey: .connected) ?? false
        hasKey = try container.decodeIfPresent(Bool.self, forKey: .hasKey) ?? false
        userIDConfigured = try container.decodeIfPresent(Bool.self, forKey: .userIDConfigured) ?? false
        reason = try container.decodeIfPresent(String.self, forKey: .reason) ?? ""
    }
}

struct ZoteroPushPaper: Encodable {
    var title: String
    var authors: [String]
    var year: Int?
    var doi: String?
    var url: String?
    var abstract: String?
    var notes: String?
    var updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case title, authors, year, doi, url, abstract, notes
        case updatedAt = "updated_at"
    }

    init(paper: Paper) {
        self.title = paper.title
        self.authors = paper.authors.map(\.displayName)
        self.year = paper.publishedAt.map { Calendar.current.component(.year, from: $0) }
        self.doi = paper.doi
        self.url = paper.pdfUrl?.absoluteString
        self.abstract = paper.abstract
        self.notes = nil
        self.updatedAt = paper.publishedAt.map { ISO8601DateFormatter().string(from: $0) }
    }
}

struct ZoteroPushResponse: Decodable {
    var pushed: Int
    var failedKeys: [String]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        pushed = try container.decodeIfPresent(Int.self, forKey: .pushed) ?? 0
        // "failed" is a Zotero key -> failure-detail object; only the
        // keys matter to the UI.
        if let failed = try? container.decode([String: ZoteroPushFailure].self, forKey: .failed) {
            failedKeys = failed.map(\.key).sorted()
        } else {
            failedKeys = []
        }
    }

    private struct ZoteroPushFailure: Decodable {}

    private enum CodingKeys: String, CodingKey {
        case pushed, failed
    }
}

// MARK: - Service (URLSession; move into APIClient.swift per the report)

enum ZoteroSyncError: Error, LocalizedError {
    case notConfigured
    case backend(String)
    case invalidResponse

    var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "未配置后端：请先在设置里填写后端地址。"
        case .backend(let reason):
            return reason
        case .invalidResponse:
            return "后端返回了无法解析的内容，请重试。"
        }
    }
}

/// Thin client for the three Zotero sync routes. Deliberately separate
/// from `APIClient` (see the file header): the shared client file is
/// owned by the handoff, and this service is dropped in verbatim when
/// its methods move there.
struct ZoteroSyncService {
    private let baseURL: URL?
    private let session: URLSession

    init(baseURLString: String, session: URLSession = .shared) {
        self.baseURL = URL(string: baseURLString).flatMap { $0.scheme != nil ? $0 : nil }
        self.session = session
    }

    func status() async throws -> ZoteroStatusResponse {
        try await get(path: "/api/v1/plugins/zotero/status")
    }

    func pull(localItems: [ZoteroSyncItem]) async throws -> ZoteroPullResponse {
        struct PullRequest: Encodable {
            var localItems: [ZoteroSyncItem]

            enum CodingKeys: String, CodingKey {
                case localItems = "local_items"
            }
        }
        return try await post(path: "/api/v1/plugins/zotero/pull",
                              body: PullRequest(localItems: localItems))
    }

    func push(papers: [ZoteroPushPaper]) async throws -> ZoteroPushResponse {
        struct PushRequest: Encodable {
            var papers: [ZoteroPushPaper]
        }
        return try await post(path: "/api/v1/plugins/zotero/push",
                              body: PushRequest(papers: papers))
    }

    private func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }

    private struct ErrorDetail: Decodable {
        var detail: String?
    }

    private func backendReason(from data: Data, fallback: String) -> String {
        if let decoded = try? decoder().decode(ErrorDetail.self, from: data),
           let detail = decoded.detail, !detail.isEmpty {
            return detail
        }
        return fallback
    }

    private func get<T: Decodable>(path: String) async throws -> T {
        guard let baseURL else { throw ZoteroSyncError.notConfigured }
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = "GET"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw ZoteroSyncError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw ZoteroSyncError.backend(backendReason(from: data, fallback: "后端返回 HTTP \(http.statusCode)。"))
        }
        return try decoder().decode(T.self, from: data)
    }

    private func post<T: Decodable, B: Encodable>(path: String, body: B) async throws -> T {
        guard let baseURL else { throw ZoteroSyncError.notConfigured }
        var request = URLRequest(url: baseURL.appendingPathComponent(path))
        request.httpMethod = "POST"
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        request.httpBody = try encoder.encode(body)
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw ZoteroSyncError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw ZoteroSyncError.backend(backendReason(from: data, fallback: "后端返回 HTTP \(http.statusCode)。"))
        }
        return try decoder().decode(T.self, from: data)
    }
}
