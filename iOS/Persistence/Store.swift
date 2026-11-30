import Foundation
import SwiftData

/// Persistence decision — exactly one store, SwiftData.
/// GRDB/SQLite + FTS5 was considered; it is NOT used. SwiftData was chosen
/// because the data model is small (papers, subscriptions, highlights),
/// iCloud sync is a future option, and it removes a third-party dependency.
/// Full-text search runs through SearchEngine in memory over the stored
/// papers (the corpus is a daily digest, not a web-scale index); if the
/// library grows past ~50k papers, revisit FTS5 then — do not add a second
/// store speculatively.
///
/// Stored* types are the persisted shapes; the domain structs in
/// Core/Models.swift (Paper, Subscription, Highlight) are what the UI uses.
/// Conversion is explicit, in both directions, below.

@Model
final class StoredPaper {
    @Attribute(.unique) var id: String
    var title: String
    var authorsJSON: String
    var doi: String?
    var pmid: String?
    var arxivId: String?
    var journal: String?
    var publishedAt: Date?
    var abstractText: String?
    var keywordsJSON: String
    var source: String
    var sourceTypeRaw: String
    var openAccess: Bool
    var pdfURLString: String?
    var imageURLString: String?
    var isSaved: Bool
    var isRead: Bool
    var savedAt: Date?
    /// When this row was last (re)fetched. Drives the Today cache: rows
    /// older than 24h are stale and never shown on cold start (see
    /// `fetchCachedTodayPapers`). Nil only for rows written before this
    /// field existed; those are treated as expired.
    var cachedAt: Date?

    init(paper: Paper) {
        self.id = paper.id
        self.title = paper.title
        self.authorsJSON = (try? JSONEncoder().encode(paper.authors)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        self.doi = paper.doi
        self.pmid = paper.pmid
        self.arxivId = paper.arxivId
        self.journal = paper.journal
        self.publishedAt = paper.publishedAt
        self.abstractText = paper.abstract
        self.keywordsJSON = (try? JSONEncoder().encode(paper.keywords)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        self.source = paper.source
        self.sourceTypeRaw = paper.sourceType.rawValue
        self.openAccess = paper.openAccess
        self.pdfURLString = paper.pdfUrl?.absoluteString
        self.imageURLString = paper.imageURL?.absoluteString
        self.isSaved = false
        self.isRead = false
        self.savedAt = nil
        self.cachedAt = Date()
    }

    /// Refreshes the stored metadata from a newly fetched copy of the
    /// same paper. Never touches isSaved / isRead / savedAt: a refresh
    /// must not un-save or un-read a paper.
    func update(from paper: Paper) {
        title = paper.title
        authorsJSON = (try? JSONEncoder().encode(paper.authors)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        doi = paper.doi
        pmid = paper.pmid
        arxivId = paper.arxivId
        journal = paper.journal
        publishedAt = paper.publishedAt
        abstractText = paper.abstract
        keywordsJSON = (try? JSONEncoder().encode(paper.keywords)).flatMap { String(data: $0, encoding: .utf8) } ?? "[]"
        source = paper.source
        sourceTypeRaw = paper.sourceType.rawValue
        openAccess = paper.openAccess
        pdfURLString = paper.pdfUrl?.absoluteString
        imageURLString = paper.imageURL?.absoluteString
        cachedAt = Date()
    }

    func toPaper() -> Paper {
        let authors = (try? JSONDecoder().decode([Author].self, from: Data(authorsJSON.utf8))) ?? []
        let keywords = (try? JSONDecoder().decode([String].self, from: Data(keywordsJSON.utf8))) ?? []
        return Paper(
            id: id, title: title, authors: authors, doi: doi, pmid: pmid, arxivId: arxivId,
            journal: journal, publishedAt: publishedAt, abstract: abstractText, keywords: keywords,
            source: source, sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            openAccess: openAccess, pdfUrl: pdfURLString.flatMap(URL.init(string:)),
            imageURL: imageURLString.flatMap(URL.init(string:)), versions: []
        )
    }
}

/// Migration note (2026-11-30): unreadCount / lastCheckedAt /
/// websiteURLString / updateFrequencyRaw / lastError were added with
/// defaults (0 / nil / "Daily"); SwiftData lightweight migration handles
/// existing stores, no manual migration step. Rows written before the
/// new columns existed read back as 0 / nil / .daily.
///
/// Sync columns (2026-11-30, C group): `updatedAt` is the last-write
/// stamp for last-writer-wins sync (bumped only by user-meaningful
/// edits — title / URL / collection / pause / frequency — never by
/// refresh bookkeeping like unreadCount / lastCheckedAt, so a routine
/// pull cannot claim recency over a real edit on another device);
/// `deletedAt` is the tombstone: a deleted subscription keeps its row
/// with `deletedAt` set until the server acknowledges the deletion, so
/// an offline delete is not lost. Both have defaults, same lightweight
/// migration story; rows written before them read back as "now" /
/// "not deleted".
@Model
final class StoredSubscription {
    @Attribute(.unique) var id: UUID
    var title: String
    var feedURLString: String?
    var websiteURLString: String?
    var sourceTypeRaw: String
    var collectionID: UUID?
    var feedStatusRaw: String
    var isPaused: Bool
    var sortOrder: Int
    /// Unread badge count for this subscription. Only ever changed by
    /// AppState (refresh adds genuinely new papers, opening a paper
    /// subtracts one); the store just holds the number.
    var unreadCount: Int = 0
    var lastCheckedAt: Date?
    /// Raw value of UpdateFrequency (.hourly/.daily/.alternateDays/
    /// .weekly/.manual). Stored as a String so an unknown future value
    /// degrades to .daily instead of failing the row.
    var updateFrequencyRaw: String = UpdateFrequency.daily.rawValue
    var lastError: String?
    var updatedAt: Date = Date()
    var deletedAt: Date? = nil

    init(subscription: Subscription, sortOrder: Int = 0) {
        self.id = subscription.id
        self.title = subscription.title
        self.feedURLString = subscription.feedURL?.absoluteString
        self.websiteURLString = subscription.websiteURL?.absoluteString
        self.sourceTypeRaw = subscription.sourceType.rawValue
        self.collectionID = subscription.collectionID
        self.feedStatusRaw = subscription.feedStatus.rawValue
        self.isPaused = subscription.isPaused
        self.sortOrder = sortOrder
        self.unreadCount = subscription.unreadCount
        self.lastCheckedAt = subscription.lastCheckedAt
        self.updateFrequencyRaw = subscription.updateFrequency.rawValue
        self.lastError = subscription.lastError
    }

    func toSubscription() -> Subscription {
        Subscription(
            id: id, title: title,
            feedURL: feedURLString.flatMap(URL.init(string:)),
            websiteURL: websiteURLString.flatMap(URL.init(string:)),
            sourceType: SourceType(rawValue: sourceTypeRaw) ?? .rss,
            collectionID: collectionID,
            feedStatus: FeedStatus(rawValue: feedStatusRaw) ?? .unknown,
            updateFrequency: UpdateFrequency(rawValue: updateFrequencyRaw) ?? .daily,
            isPaused: isPaused,
            unreadCount: unreadCount,
            lastCheckedAt: lastCheckedAt,
            lastError: lastError
        )
    }
}

@Model
final class StoredCollection {
    @Attribute(.unique) var id: UUID
    var name: String
    var sortOrder: Int

    init(collection: Collection) {
        self.id = collection.id
        self.name = collection.name
        self.sortOrder = collection.sortOrder
    }

    func toCollection() -> Collection {
        Collection(id: id, name: name, sortOrder: sortOrder)
    }
}

@Model
final class StoredHighlight {
    @Attribute(.unique) var id: UUID
    var paperID: String
    var text: String
    var note: String?
    var colorRaw: String
    var createdAt: Date
    // Optional columns (lightweight migration: new nullable columns need
    // no data move). See Highlight.rangeLocation/rangeLength.
    var rangeLocation: Int?
    var rangeLength: Int?

    init(highlight: Highlight) {
        self.id = highlight.id
        self.paperID = highlight.paperID
        self.text = highlight.text
        self.note = highlight.note
        self.colorRaw = highlight.color.rawValue
        self.createdAt = highlight.createdAt
        self.rangeLocation = highlight.rangeLocation
        self.rangeLength = highlight.rangeLength
    }

    func toHighlight() -> Highlight {
        Highlight(id: id, paperID: paperID, text: text, note: note,
                  color: HighlightColor(rawValue: colorRaw) ?? .yellow, createdAt: createdAt,
                  rangeLocation: rangeLocation, rangeLength: rangeLength)
    }
}

/// One article-level note per paper (真机反馈轮 2026-11-30：`PaperNote`
/// 模型一直在 Models.swift 里，但从未有对应的 @Model、Store 方法
/// 或 UI，整篇笔记功能根本不存在）。`paperID` 唯一：一篇文章
/// 只有一条笔记，重复保存是更新不是新增。新增模型类型走
/// SwiftData 轻量迁移（新表，无旧行要迁）。
@Model
final class StoredPaperNote {
    @Attribute(.unique) var paperID: String
    var body: String
    var updatedAt: Date

    init(note: PaperNote) {
        self.paperID = note.paperID
        self.body = note.body
        self.updatedAt = note.updatedAt
    }

    func toPaperNote() -> PaperNote {
        PaperNote(paperID: paperID, body: body, updatedAt: updatedAt)
    }
}

/// Small data-access helpers used by the views. The views themselves use
/// `@Query` where a live list is needed; these helpers cover one-shot
/// upserts (refresh, OPML import) from background tasks.
enum Store {
    /// Upserts papers into the Today cache. A row that already exists has
    /// its metadata refreshed (and its cachedAt touched) but keeps its
    /// isSaved / isRead / savedAt — a refresh must never un-save or
    /// un-read a paper. Pass `isRead` / `isSaved` only when the caller
    /// knows the flag's new value (open-in-Reader, toggle-save); nil
    /// leaves the stored flag alone.
    @MainActor
    static func upsertPapers(_ papers: [Paper], in context: ModelContext, isRead: Bool? = nil, isSaved: Bool? = nil) {
        for paper in papers {
            let id = paper.id
            let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.id == id })
            if let row = try? context.fetch(descriptor).first {
                row.update(from: paper)
                applyPaperFlags(row, isRead: isRead, isSaved: isSaved)
            } else {
                let row = StoredPaper(paper: paper)
                applyPaperFlags(row, isRead: isRead, isSaved: isSaved)
                context.insert(row)
            }
        }
        try? context.save()
    }

    /// Applies explicit isRead / isSaved flags to a row (insert or
    /// update path). `savedAt` follows isSaved: set on save, cleared
    /// on un-save. @MainActor: it mutates a @Model row, and every caller
    /// is @MainActor — keeping this nonisolated would leave a
    /// MainActor-isolated row touched from nonisolated code if the SDK
    /// ever isolates @Model types, so the annotation is load-bearing
    /// under Swift 6 complete concurrency.
    @MainActor
    private static func applyPaperFlags(_ row: StoredPaper, isRead: Bool?, isSaved: Bool?) {
        if let isRead { row.isRead = isRead }
        if let isSaved {
            row.isSaved = isSaved
            row.savedAt = isSaved ? (row.savedAt ?? Date()) : nil
        }
    }

    /// All stored paper ids, for "is this paper new?" checks at refresh
    /// time. No paper bodies are loaded.
    @MainActor
    static func fetchPaperIDs(in context: ModelContext) -> Set<String> {
        let descriptor = FetchDescriptor<StoredPaper>()
        return Set((try? context.fetch(descriptor))?.map(\.id) ?? [])
    }

    /// Every stored paper, newest first. Used to rebuild the download
    /// index from filenames (title -> id mapping) at launch.
    @MainActor
    static func fetchPapers(in context: ModelContext) -> [Paper] {
        let descriptor = FetchDescriptor<StoredPaper>(sortBy: [SortDescriptor(\.publishedAt, order: .reverse)])
        return (try? context.fetch(descriptor))?.map { $0.toPaper() } ?? []
    }

    /// Saved (bookmarked) papers, most recently saved first. This is
    /// what restores AppState.savedPapers at launch.
    @MainActor
    static func fetchSavedPapers(in context: ModelContext) -> [Paper] {
        let descriptor = FetchDescriptor<StoredPaper>(
            predicate: #Predicate { $0.isSaved == true },
            sortBy: [SortDescriptor(\.savedAt, order: .reverse)])
        return (try? context.fetch(descriptor))?.map { $0.toPaper() } ?? []
    }

    /// Ids of every paper already marked read, for the "decrement unread
    /// only once per paper" guard in AppState.recordRead.
    @MainActor
    static func fetchReadPaperIDs(in context: ModelContext) -> Set<String> {
        let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.isRead == true })
        return Set((try? context.fetch(descriptor))?.map(\.id) ?? [])
    }

    /// The Today cache: papers fetched within the last `maxAge` seconds,
    /// newest first. Rows with no cachedAt (written before the field
    /// existed) count as expired and are never returned, so a cold start
    /// can never show a cache older than a day. The age filter runs in
    /// Swift, not in the predicate — the corpus is a daily digest, and
    /// it keeps the fetch free of optional-comparison predicate edge cases.
    @MainActor
    static func fetchCachedTodayPapers(maxAge: TimeInterval, in context: ModelContext) -> [Paper] {
        let cutoff = Date().addingTimeInterval(-maxAge)
        let descriptor = FetchDescriptor<StoredPaper>(sortBy: [SortDescriptor(\.publishedAt, order: .reverse)])
        let rows = (try? context.fetch(descriptor)) ?? []
        return rows.filter { ($0.cachedAt ?? .distantPast) >= cutoff }.map { $0.toPaper() }
    }

    /// Marks one paper read, inserting its row when the paper was never
    /// cached (e.g. opened from Search or a detail page). Returns true
    /// when the paper was already read, so the caller can skip the
    /// unread-count decrement for a re-open.
    @MainActor
    @discardableResult
    static func markPaperRead(_ paper: Paper, in context: ModelContext) -> Bool {
        let id = paper.id
        let descriptor = FetchDescriptor<StoredPaper>(predicate: #Predicate { $0.id == id })
        if let row = try? context.fetch(descriptor).first {
            let wasRead = row.isRead
            row.isRead = true
            try? context.save()
            return wasRead
        }
        let row = StoredPaper(paper: paper)
        row.isRead = true
        context.insert(row)
        try? context.save()
        return false
    }

    /// Sets one paper's saved flag, inserting its row when the paper was
    /// never cached. Un-saving keeps the row (it may still be in the
    /// Today cache or the read history); only the flag flips.
    @MainActor
    static func setPaperSaved(_ paper: Paper, isSaved: Bool, in context: ModelContext) {
        upsertPapers([paper], in: context, isSaved: isSaved)
    }

    /// Marks every stored paper read (AppState.markAllRead). Does not
    /// delete anything.
    @MainActor
    static func markAllPapersRead(in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredPaper>()
        for row in (try? context.fetch(descriptor)) ?? [] {
            row.isRead = true
        }
        try? context.save()
    }

    @MainActor
    static func upsertSubscriptions(_ subscriptions: [Subscription], in context: ModelContext) {
        for (index, subscription) in subscriptions.enumerated() {
            let id = subscription.id
            let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
            if let row = try? context.fetch(descriptor).first {
                // Re-importing a subscription deleted earlier is an
                // un-delete: clear the tombstone (and mark it dirty so
                // the resurrect syncs) instead of silently keeping it
                // deleted. A live row is still left alone.
                if row.deletedAt != nil {
                    row.deletedAt = nil
                    row.updatedAt = Date()
                }
                continue
            }
            context.insert(StoredSubscription(subscription: subscription, sortOrder: index))
        }
        try? context.save()
    }

    /// Upsert OPML groups the same way as subscriptions: a group whose id
    /// already exists is left alone, so re-importing the same file adds
    /// nothing. Group ids are uuid5 of the category name (see
    /// Core/UUIDv5.swift), so the same group always has the same id.
    @MainActor
    static func upsertCollections(_ collections: [Collection], in context: ModelContext) {
        for collection in collections {
            let id = collection.id
            let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
            if (try? context.fetch(descriptor).first) != nil { continue }
            context.insert(StoredCollection(collection: collection))
        }
        try? context.save()
    }

    /// Persisted groups, in display order. Empty when nothing was ever imported.
    @MainActor
    static func fetchCollections(in context: ModelContext) -> [Collection] {
        let descriptor = FetchDescriptor<StoredCollection>(sortBy: [SortDescriptor(\.sortOrder)])
        return (try? context.fetch(descriptor))?.map { $0.toCollection() } ?? []
    }

    // MARK: - Deletes / renames / updates (2026-11-30, Feeds fix)

    /// Deletes one subscription from SwiftData. Callers must remove it
    /// from `AppState.subscriptions` as well; deleting from memory alone
    /// is what made "deleted" subscriptions come back after relaunch.
    ///
    /// Sync (2026-11-30, C group): this writes a tombstone, not a hard
    /// delete — the row stays with `deletedAt` set until the server
    /// acknowledges the deletion in a sync push, so an offline delete
    /// is never lost. `fetchSubscriptions` hides tombstoned rows, so
    /// the UI still treats the subscription as gone immediately.
    /// Use `purgeSyncedTombstones` (called by the sync push) to remove
    /// acknowledged tombstones for good.
    @MainActor
    static func deleteSubscription(_ id: UUID, in context: ModelContext) {
        deleteSubscriptions([id], in: context)
    }

    /// Deletes several subscriptions from SwiftData (tombstones; see
    /// `deleteSubscription`).
    @MainActor
    static func deleteSubscriptions(_ ids: [UUID], in context: ModelContext) {
        guard !ids.isEmpty else { return }
        let idSet = Set(ids)
        let descriptor = FetchDescriptor<StoredSubscription>()
        let rows = (try? context.fetch(descriptor)) ?? []
        let now = Date()
        for row in rows where idSet.contains(row.id) && row.deletedAt == nil {
            row.deletedAt = now
            row.updatedAt = now
        }
        try? context.save()
    }

    /// Removes tombstoned rows the server has acknowledged (their ids
    /// were in a sync push's `applied` list). Never called for a
    /// tombstone the server has not seen: that is what would lose an
    /// offline delete.
    @MainActor
    static func purgeSyncedTombstones(_ ids: [UUID], in context: ModelContext) {
        guard !ids.isEmpty else { return }
        let idSet = Set(ids)
        let descriptor = FetchDescriptor<StoredSubscription>()
        let rows = (try? context.fetch(descriptor)) ?? []
        for row in rows where idSet.contains(row.id) && row.deletedAt != nil {
            context.delete(row)
        }
        try? context.save()
    }

    /// Deletes one collection (group) from SwiftData. Does NOT touch
    /// subscriptions: the caller decides first whether they move to
    /// "Uncategorised" or are deleted with the group.
    @MainActor
    static func deleteCollection(_ id: UUID, in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
        if let row = try? context.fetch(descriptor).first {
            context.delete(row)
        }
        try? context.save()
    }

    /// Renames a collection in SwiftData. No-op when the collection was
    /// never persisted (e.g. a sample-data group): the in-memory rename
    /// in the view still applies.
    @MainActor
    static func renameCollection(_ id: UUID, to name: String, in context: ModelContext) {
        let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return }
        row.name = name
        try? context.save()
    }

    /// Updates the persisted fields of a subscription that already has a
    /// row. Writes the full field set: title, feed URL, website URL,
    /// source type, collection, status, paused, update frequency,
    /// unread count, last checked time and last error. Never inserts: a
    /// subscription that only lives in memory must not leak into the
    /// store through an update.
    ///
    /// Sync (2026-11-30, C group): `updatedAt` is bumped only when a
    /// user-meaningful field changed (title / feed URL / website URL /
    /// source type / collection / paused / update frequency). Refresh
    /// bookkeeping (unreadCount / lastCheckedAt / lastError / feed
    /// status) never bumps it, so a routine pull cannot claim recency
    /// over a real edit made on another device.
    @MainActor
    static func updateSubscription(_ subscription: Subscription, in context: ModelContext) {
        let id = subscription.id
        let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return }
        let meaningfulChange =
            row.title != subscription.title
            || row.feedURLString != subscription.feedURL?.absoluteString
            || row.websiteURLString != subscription.websiteURL?.absoluteString
            || row.sourceTypeRaw != subscription.sourceType.rawValue
            || row.collectionID != subscription.collectionID
            || row.isPaused != subscription.isPaused
            || row.updateFrequencyRaw != subscription.updateFrequency.rawValue
        row.title = subscription.title
        row.feedURLString = subscription.feedURL?.absoluteString
        row.websiteURLString = subscription.websiteURL?.absoluteString
        row.sourceTypeRaw = subscription.sourceType.rawValue
        row.collectionID = subscription.collectionID
        row.feedStatusRaw = subscription.feedStatus.rawValue
        row.isPaused = subscription.isPaused
        row.updateFrequencyRaw = subscription.updateFrequency.rawValue
        row.unreadCount = subscription.unreadCount
        row.lastCheckedAt = subscription.lastCheckedAt
        row.lastError = subscription.lastError
        if meaningfulChange {
            row.updatedAt = Date()
        }
        try? context.save()
    }

    /// Batch version of `updateSubscription`: updates every row that
    /// already exists, leaves the stored order untouched.
    @MainActor
    static func updateSubscriptions(_ subscriptions: [Subscription], in context: ModelContext) {
        for subscription in subscriptions {
            updateSubscription(subscription, in: context)
        }
    }

    /// Persists a drag-to-reorder: the stored `sortOrder` of each existing
    /// row becomes its index in the given (in-memory) order.
    @MainActor
    static func saveSubscriptionOrder(_ subscriptions: [Subscription], in context: ModelContext) {
        for (index, subscription) in subscriptions.enumerated() {
            let id = subscription.id
            let descriptor = FetchDescriptor<StoredSubscription>(predicate: #Predicate { $0.id == id })
            guard let row = try? context.fetch(descriptor).first else { continue }
            row.sortOrder = index
        }
        try? context.save()
    }

    /// Same as `saveSubscriptionOrder`, for collections: persists the
    /// drag/menu reorder of groups so it survives relaunch (previously
    /// the collection order was only written back to memory).
    @MainActor
    static func saveCollectionOrder(_ collections: [Collection], in context: ModelContext) {
        for (index, collection) in collections.enumerated() {
            let id = collection.id
            let descriptor = FetchDescriptor<StoredCollection>(predicate: #Predicate { $0.id == id })
            guard let row = try? context.fetch(descriptor).first else { continue }
            row.sortOrder = index
        }
        try? context.save()
    }

    /// Persisted subscriptions, in stored order. Empty when nothing was ever imported.
    /// Tombstoned rows (deleted, awaiting sync acknowledgement) are
    /// hidden: the UI treats a deleted subscription as gone at once,
    /// even before the server has seen the deletion.
    @MainActor
    static func fetchSubscriptions(in context: ModelContext) -> [Subscription] {
        let descriptor = FetchDescriptor<StoredSubscription>(sortBy: [SortDescriptor(\.sortOrder)])
        return ((try? context.fetch(descriptor)) ?? [])
            .filter { $0.deletedAt == nil }
            .map { $0.toSubscription() }
    }

    /// The persisted library for launch restore: groups + subscriptions as
    /// last imported. Returns nil when nothing was ever imported, so the
    /// caller keeps the empty first-launch state. (SampleData is empty;
    /// there is no sample fallback any more.)
    @MainActor
    static func loadLibrary(in context: ModelContext) -> (collections: [Collection], subscriptions: [Subscription])? {
        let collections = fetchCollections(in: context)
        let subscriptions = fetchSubscriptions(in: context)
        guard !collections.isEmpty || !subscriptions.isEmpty else { return nil }
        return (collections, subscriptions)
    }

    // MARK: - Highlights & paper notes (真机反馈轮 2026-11-30)
    //
    // 高亮原来只能新建：无编辑、无删除、保存 `try?` 静默吞错；
    // 整篇笔记（PaperNote）则根本没有 Store 层。以下四个方法是
    // Reader 的高亮/笔记编辑器调用的唯一写入口，全部返回是否
    // 成功，失败时 UI 给中文原因而不是静默。
    //
    // 错误处理轮（2026-11-30）：写操作返回 `Result<Void, StoreError>`
    // 而不是 Bool，调用方能区分“找不到这条记录”与“保存失败”，
    // 各给一句中文原因。没有把 Store 全改成 throws：只有这几个有
    // 用户可见提示的调用链改了，其余方法保持原样。
    enum StoreError: Error, LocalizedError {
        case notFound(String)
        case saveFailed

        var errorDescription: String? {
            switch self {
            case .notFound(let what): return "找不到\(what)，可能已被删除。"
            case .saveFailed: return "保存失败，请检查存储空间后重试。"
            }
        }
    }

    /// Updates one highlight's text / note. Returns false when no row
    /// with that id exists (already deleted elsewhere).
    @MainActor
    @discardableResult
    static func updateHighlight(id: UUID, text: String, note: String?, in context: ModelContext) -> Result<Void, StoreError> {
        let descriptor = FetchDescriptor<StoredHighlight>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return .failure(.notFound("这条高亮")) }
        row.text = text
        row.note = note
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    /// Deletes one highlight. Returns false when no row with that id exists.
    @MainActor
    @discardableResult
    static func deleteHighlight(id: UUID, in context: ModelContext) -> Result<Void, StoreError> {
        let descriptor = FetchDescriptor<StoredHighlight>(predicate: #Predicate { $0.id == id })
        guard let row = try? context.fetch(descriptor).first else { return .failure(.notFound("这条高亮")) }
        context.delete(row)
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    /// The saved note for one paper, if any. One note per paper.
    @MainActor
    static func fetchPaperNote(paperID: String, in context: ModelContext) -> PaperNote? {
        let descriptor = FetchDescriptor<StoredPaperNote>(predicate: #Predicate { $0.paperID == paperID })
        return try? context.fetch(descriptor).first?.toPaperNote()
    }

    /// Saves (inserts or updates) one paper's note. Returns false only
    /// when the save itself throws; callers surface that in Chinese.
    @MainActor
    @discardableResult
    static func savePaperNote(_ note: PaperNote, in context: ModelContext) -> Result<Void, StoreError> {
        let paperID = note.paperID
        let descriptor = FetchDescriptor<StoredPaperNote>(predicate: #Predicate { $0.paperID == paperID })
        if let row = try? context.fetch(descriptor).first {
            row.body = note.body
            row.updatedAt = note.updatedAt
        } else {
            context.insert(StoredPaperNote(note: note))
        }
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    /// Deletes one paper's note. Returns false when there was no note.
    @MainActor
    @discardableResult
    static func deletePaperNote(paperID: String, in context: ModelContext) -> Result<Void, StoreError> {
        let descriptor = FetchDescriptor<StoredPaperNote>(predicate: #Predicate { $0.paperID == paperID })
        guard let row = try? context.fetch(descriptor).first else { return .failure(.notFound("这篇的笔记")) }
        context.delete(row)
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    // MARK: - Subscription sync (2026-11-30, C group)
    //
    // Direction: neither side is master. Key is the subscription UUID
    // (`StoredSubscription.id`, stored server-side as `client_uuid`;
    // backend-created rows resolve by their stable uuid5 `id`). Conflict
    // rule is last-writer-wins on `updated_at` — ties included: on equal
    // stamps the INCOMING change wins, on both sides of the wire. The
    // server applies a pushed change when local_ts >= remote_ts; this
    // client applies a pulled change (and a tombstone) when
    // remoteAt >= the local stamp. The two sides must stay mirror
    // images: flipping one side's tie rule would make a tie flip-flop
    // between push and pull. A tie is therefore deterministic for a
    // given push order (the last pusher wins) but order-dependent, not
    // content-determined — two devices editing the same row at the same
    // stamp keep whoever pushed last. The server returns conflict
    // winners in `changes` even when they are older than `since`, so a
    // loser is never stuck holding its losing value.
    //
    // Legacy-`updatedAt` hazard (known, not fixable by a lightweight
    // migration): `StoredSubscription.updatedAt` defaults to `Date()`,
    // so rows written before the sync columns existed read back as
    // "now" (migration time) on first launch after the upgrade. On the
    // first sync those rows are all dirty with a fresh stamp and can
    // beat a genuinely newer server edit. The server treats its own
    // legacy rows the opposite way (epoch). If a first-sync clobber is
    // ever observed, the fix is a manual migration that stamps legacy
    // rows `distantPast`, not a change to the tie rule.
    //
    // Deletion is a tombstone (`deletedAt`): a deleted row is pushed as
    // a deleted change, the server soft-deletes its row, and other
    // devices learn the deletion when they pull the tombstone.
    //
    // Offline behaviour: a failed push or pull throws and NOTHING is
    // applied anywhere — local rows (including tombstones) are kept
    // verbatim and the watermark does not advance, so the next sync
    // retries the same changes. The caller (AppState) surfaces the
    // error; sync never deletes local data on failure. That includes a
    // local save that fails while applying remote changes
    // (`StoreSyncError.localSaveFailed`): the watermark must not
    // advance on top of a save that did not land, or the remote
    // changes would be skipped forever.
    //
    // Watermark: the last-sync instant is the SERVER clock returned by
    // the last successful pull (`server_time`), never the device clock,
    // so a skewed device clock cannot make a later pull miss remote
    // rows. It advances only in `pullRemoteChanges`, after the remote
    // changes were applied — the push reuses the old watermark, so a
    // conflict winner is never filtered out of the pull.

    /// Sync report for one `syncSubscriptions` round.
    struct SubscriptionSyncReport {
        var pushed: Int      // local changes the server applied
        var pulled: Int      // remote changes applied locally
        var rejected: [String]  // client UUIDs that lost last-writer-wins
    }

    /// Thrown when applying remote changes (or purging acknowledged
    /// tombstones) could not be saved locally. Callers must not advance
    /// the watermark or purge tombstones after this: the remote changes
    /// were not durably applied and the next sync must retry them.
    enum StoreSyncError: Error, LocalizedError {
        case localSaveFailed

        var errorDescription: String? {
            switch self {
            case .localSaveFailed:
                return "本地保存同步结果失败，未推进同步进度，下次联网时重试。"
            }
        }
    }

    /// UserDefaults key for the last-sync watermark (server clock).
    private static let lastSyncKey = "scholarfeed.subscriptionSync.lastSyncedAt"

    static func loadLastSyncDate() -> Date? {
        UserDefaults.standard.object(forKey: lastSyncKey) as? Date
    }

    private static func saveLastSyncDate(_ date: Date) {
        UserDefaults.standard.set(date, forKey: lastSyncKey)
    }

    /// Backend slug for an update frequency ("Daily" -> "daily",
    /// "Alternate days" -> "alternate_days"). The backend rejects any
    /// other spelling, so this mapping is the only place the conversion
    /// lives.
    private static func backendFrequencySlug(_ frequency: UpdateFrequency) -> String {
        switch frequency {
        case .hourly: return "hourly"
        case .daily: return "daily"
        case .alternateDays: return "alternate_days"
        case .weekly: return "weekly"
        case .manual: return "manual"
        }
    }

    /// Local changes since the last sync: every row (tombstones
    /// included) whose `updatedAt` is newer than the watermark, oldest
    /// first. `nil` watermark means "first sync": everything is dirty.
    @MainActor
    static func fetchDirtySubscriptionChanges(since lastSync: Date?, in context: ModelContext) -> [SubscriptionSyncChange] {
        let descriptor = FetchDescriptor<StoredSubscription>(sortBy: [SortDescriptor(\.updatedAt)])
        let rows = (try? context.fetch(descriptor)) ?? []
        let dirty = rows.filter { lastSync == nil || $0.updatedAt > lastSync! }
        let categoryNames = Dictionary(uniqueKeysWithValues: fetchCollections(in: context).map { ($0.id, $0.name) })
        return dirty.map { row in
            SubscriptionSyncChange(
                id: row.id,
                title: row.deletedAt == nil ? row.title : nil,
                feedURL: row.deletedAt == nil ? row.feedURLString : nil,
                websiteURL: row.deletedAt == nil ? row.websiteURLString : nil,
                updateFrequency: row.deletedAt == nil
                    ? backendFrequencySlug(UpdateFrequency(rawValue: row.updateFrequencyRaw) ?? .daily) : nil,
                enabled: row.deletedAt == nil ? !row.isPaused : nil,
                category: row.deletedAt == nil
                    ? row.collectionID.flatMap { categoryNames[$0] } : nil,
                updatedAt: row.updatedAt,
                deletedAt: row.deletedAt,
                isDeleted: row.deletedAt != nil
            )
        }
    }

    /// Applies remote changes (from a sync push or pull) to local rows.
    /// Last-writer-wins per row on `updatedAt`, compared against the
    /// local row's stamp; ties go to the incoming (remote) change — the
    /// mirror of the server's tie rule (see the sync header comment).
    /// A remote tombstone deletes the local row only when the local row
    /// is not newer (a newer local edit survives and the next push
    /// resurrects the server row). Unread counts, last checked times
    /// and last errors are local operational state and are never
    /// overwritten by a remote change. Idempotent: applying the same
    /// remote list twice changes nothing the second time.
    /// Returns false when the final save failed: the caller must then
    /// throw (`StoreSyncError.localSaveFailed`) instead of advancing
    /// the watermark or purging tombstones.
    @MainActor
    @discardableResult
    static func applyRemoteSubscriptionChanges(_ changes: [BackendSubscription], in context: ModelContext) -> Bool {
        guard !changes.isEmpty else { return true }
        var rows = (try? context.fetch(FetchDescriptor<StoredSubscription>())) ?? []
        let collections = fetchCollections(in: context)
        for change in changes {
            let row = rows.first { $0.id == change.id || $0.id == change.clientUUID }
            let remoteAt = change.updatedAt ?? .distantPast
            if change.isDeleted {
                if let row, row.updatedAt <= remoteAt {
                    context.delete(row)
                    rows.removeAll { $0.id == row.id }
                }
                continue
            }
            if let row {
                guard remoteAt >= row.updatedAt else { continue }
                applyRemoteFields(change, to: row, collections: collections)
                row.updatedAt = change.updatedAt ?? Date()
            } else {
                let subscription = change.subscription
                let newRow = StoredSubscription(subscription: subscription, sortOrder: rows.count)
                applyRemoteFields(change, to: newRow, collections: collections)
                newRow.updatedAt = change.updatedAt ?? Date()
                context.insert(newRow)
                rows.append(newRow)
            }
        }
        do {
            try context.save()
            return true
        } catch {
            return false
        }
    }

    /// Copies the sync-relevant fields of a remote subscription onto a
    /// local row. Category arrives as a name; it maps to a local
    /// collection id only when a collection with that name exists —
    /// otherwise the subscription lands ungrouped rather than inventing
    /// a group. Feed status stays local: the backend has no such field.
    /// @MainActor for the same reason as `applyPaperFlags`: it mutates
    /// a @Model row, all callers are @MainActor.
    @MainActor
    private static func applyRemoteFields(_ change: BackendSubscription, to row: StoredSubscription, collections: [Collection]) {
        row.title = change.title
        row.feedURLString = change.feedURL?.absoluteString
        row.websiteURLString = change.websiteURL?.absoluteString
        row.sourceTypeRaw = change.sourceType.rawValue
        row.collectionID = change.category.flatMap { name in
            collections.first { $0.name == name }?.id
        }
        row.isPaused = change.isPaused
        row.updateFrequencyRaw = change.updateFrequency.rawValue
        row.deletedAt = nil
    }

    /// Pushes local changes to the backend and applies the server's
    /// answer (conflict winners included) locally. Returns the applied
    /// client UUIDs. No-ops without a network call when nothing is
    /// dirty. Throws on any failure (offline, bad status, or a local
    /// save that did not land): nothing is purged and no tombstone is
    /// removed, so the same changes are retried on the next sync.
    @MainActor
    @discardableResult
    static func pushLocalChanges(baseURLString: String, in context: ModelContext) async throws -> [String] {
        let lastSync = loadLastSyncDate()
        let changes = fetchDirtySubscriptionChanges(since: lastSync, in: context)
        guard !changes.isEmpty else { return [] }
        let result = try await APIClient(baseURLString: baseURLString)
            .syncSubscriptions(changes: changes, since: lastSync)
        guard applyRemoteSubscriptionChanges(result.changes, in: context) else {
            throw StoreSyncError.localSaveFailed
        }
        purgeSyncedTombstones(result.applied.compactMap(UUID.init(uuidString:)), in: context)
        return result.applied
    }

    /// Pulls remote changes newer than the watermark and applies them,
    /// then advances the watermark to the server clock. Throws on any
    /// failure: nothing is applied and the watermark does not advance.
    /// In particular, when the local save of the applied changes
    /// fails, the watermark stays put so the next pull re-fetches the
    /// same changes instead of skipping them forever.
    /// Returns the number of remote changes applied.
    @MainActor
    @discardableResult
    static func pullRemoteChanges(baseURLString: String, in context: ModelContext) async throws -> Int {
        let lastSync = loadLastSyncDate()
        let result = try await APIClient(baseURLString: baseURLString)
            .syncSubscriptions(changes: [], since: lastSync)
        guard applyRemoteSubscriptionChanges(result.changes, in: context) else {
            throw StoreSyncError.localSaveFailed
        }
        if let serverTime = result.serverTime {
            saveLastSyncDate(serverTime)
        }
        return result.changes.count
    }

    /// One full round: push local changes, then pull remote changes.
    /// The push reuses the old watermark (its response already carries
    /// the conflict winners); only the pull advances the watermark, so
    /// a winner is never filtered out between the two calls. Throws on
    /// the first failing leg; a push that succeeded before a pull
    /// failure is safe to retry — the pull is idempotent and the
    /// watermark was not advanced.
    @MainActor
    static func syncSubscriptions(baseURLString: String, in context: ModelContext) async throws -> SubscriptionSyncReport {
        let lastSync = loadLastSyncDate()
        let changes = fetchDirtySubscriptionChanges(since: lastSync, in: context)
        var pushed = 0
        var rejected: [String] = []
        if !changes.isEmpty {
            let result = try await APIClient(baseURLString: baseURLString)
                .syncSubscriptions(changes: changes, since: lastSync)
            pushed = result.applied.count
            rejected = result.rejected.map(\.id)
            guard applyRemoteSubscriptionChanges(result.changes, in: context) else {
                throw StoreSyncError.localSaveFailed
            }
            purgeSyncedTombstones(result.applied.compactMap(UUID.init(uuidString:)), in: context)
        }
        let pulled = try await pullRemoteChanges(baseURLString: baseURLString, in: context)
        return SubscriptionSyncReport(pushed: pushed, pulled: pulled, rejected: rejected)
    }
}
