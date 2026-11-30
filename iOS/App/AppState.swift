import Foundation
import Observation
import SwiftData

/// Single source of truth for in-memory UI state.
/// Persisted data lives in SwiftData (see Persistence/Store.swift);
/// this object only holds session state, settings and the current feed.
/// 出厂空白：todayPapers、collections、subscriptions 初始值一律为空，
/// 无示例数据；只有用户添加订阅/导入 OPML 或真实拉取成功后才有内容。
///
/// 持久化分工（2026-11-30，未读/持久化修补）：
/// - 订阅（含 unreadCount、updateFrequency、lastCheckedAt、lastError、
///   websiteURL）与论文（含 isSaved/isRead、Today 缓存）走 SwiftData，
///   经 Store；AppState 通过 restorePersistedState 绑定的 ModelContext
///   读写，拿不到 context 时只改内存、不崩。
/// - 阅读历史与已下载索引走 UserDefaults JSON（小列表，与 SearchView
///   的已保存检索同一做法；不值得为它们再加两个 @Model 类型）。
/// - 折叠状态不走这里：FeedsView 的 @AppStorage("collapsedCollectionIDs")
///   是唯一一轨，Collection.isExpanded 已删。
@Observable
final class AppState {
    // MARK: - Navigation

    enum Tab: String, CaseIterable, Hashable {
        case today, feeds, search, library
    }

    var selectedTab: Tab = .today
    var selectedPaper: Paper?
    var isShowingAddFeed = false

    /// URL/text handed over by the Share Extension, waiting to be routed.
    /// Set by `consumePendingSharedURL()` at launch; AddFeedView reads it
    /// as its initial input and clears it on appear.
    var pendingSharedURL: String?

    // MARK: - Settings (persisted via @AppStorage in SettingsView; mirrored here)

    /// Base URL of the ScholarFeed backend, e.g. https://scholarfeed.example.com
    /// Empty means "not configured": the app then works in local RSS mode only.
    /// Never hard-code a real host or key here.
    var backendBaseURL: String = ""

    /// AI filtering / ranking. Off by default in spirit: when disabled, every
    /// paper from the user's subscriptions is shown and nothing is silently
    /// dropped. The toggle lives in Settings and is honoured by TodayView.
    var aiFilteringEnabled: Bool = false

    // MARK: - Session data

    var todayPapers: [Paper] = []
    var collections: [Collection] = []
    var subscriptions: [Subscription] = []
    var savedPapers: [Paper] = []
    var readingHistory: [ReadingHistoryEntry] = []

    /// Downloaded-paper index. Backed by `_downloadedPaperIDs`: the getter
    /// exposes the set (LibraryView and ReaderView use it directly), the
    /// setter persists it to UserDefaults, so ReaderView's direct
    /// `downloadedPaperIDs.insert(...)` on download is persisted too —
    /// there is no separate save call on that path.
    private var _downloadedPaperIDs: Set<String> = []
    var downloadedPaperIDs: Set<String> {
        get { _downloadedPaperIDs }
        set {
            _downloadedPaperIDs = newValue
            persistDownloadedPaperIDs()
        }
    }

    var isRefreshing = false
    var lastRefreshDate: Date?

    /// Reason the last subscription sync failed, in Chinese (nil when
    /// the last sync succeeded or sync never ran). A failed sync never
    /// discards local data: the rows (including tombstones) are kept
    /// verbatim and retried on the next sync. `refreshToday` surfaces
    /// this through `lastRefreshError` (Today's banner) when the paper
    /// refresh itself has nothing else to report, so the failure is
    /// visible instead of silent.
    var subscriptionSyncError: String?

    /// Reason the last refresh came back empty, in Chinese (nil when the
    /// last refresh returned papers or nothing was attempted). Today shows
    /// this in its empty state when subscriptions exist, so a failed or
    /// empty pull is explained instead of a silent "暂无今日论文".
    var lastRefreshError: String?

    /// 真实数据判断：有真实论文，或至少有用户添加的订阅。
    /// 不再用 lastRefreshDate == nil 当假数据标志——一次空拉取
    /// 不应把空白伪装成已有数据，也不应把有订阅无论文说成无数据。
    var hasRealData: Bool { !todayPapers.isEmpty || !subscriptions.isEmpty }

    /// 所有订阅的未读数之和（Feeds 行读各自的 unreadCount 字段，这里
    /// 只是汇总；负数按 0 计，防御旧数据）。
    var totalUnread: Int { subscriptions.reduce(0) { $0 + max(0, $1.unreadCount) } }

    // MARK: - Persistence plumbing

    /// SwiftData context, bound once at launch by restorePersistedState
    /// (ContentView hands over its modelContext). Nil in tests / previews
    /// and before launch restore: every Store call below is guarded, so
    /// the app keeps working in memory only.
    @ObservationIgnored private var modelContext: ModelContext?

    /// Ids already marked read (restored from StoredPaper.isRead at
    /// launch, kept in sync by recordRead / markAllRead). Guards the
    /// "decrement unread only once per paper" rule.
    private var readPaperIDs: Set<String> = []

    /// UserDefaults keys for the two small JSON-persisted lists. Reading
    /// history and the download index are small, append-mostly lists;
    /// SwiftData would be a second store shape for no benefit (same
    /// pattern as SearchView's saved searches).
    private static let readingHistoryKey = "scholarfeed.readingHistory"
    private static let downloadedPaperIDsKey = "scholarfeed.downloadedPaperIDs"

    /// Today 缓存有效期：超过 1 天的缓存视为过期，冷启动不显示。
    private static let todayCacheMaxAge: TimeInterval = 24 * 60 * 60

    // MARK: - Actions

    /// App Group shared by the main app and the Share Extension (see
    /// Extensions/ShareExtension/ShareViewController.swift, which writes
    /// `pendingSharedURL` there). The group id is the existing one --
    /// do not invent another; it must be enabled for both targets in Xcode
    /// under Signing & Capabilities > App Groups.
    static let appGroupID = "group.com.abwoo.scholarfeed"

    /// Launch handoff (2026-11-30, B group): read the URL the Share
    /// Extension stored in the App Group, clear it so it is only handled
    /// once, and route it to the AddFeed flow, which recognises URLs, DOIs,
    /// journal names and keywords. Called from ScholarFeedApp on appear.
    /// No-op when the extension never wrote anything.
    @MainActor
    func consumePendingSharedURL() {
        guard let defaults = UserDefaults(suiteName: Self.appGroupID),
              let value = defaults.string(forKey: "pendingSharedURL"),
              !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        defaults.removeObject(forKey: "pendingSharedURL")
        pendingSharedURL = value
        isShowingAddFeed = true
        selectedTab = .feeds
    }

    /// Called by AddFeedView once it has copied the pending value into its
    /// input field, so a later AddFeed open starts empty.
    func clearPendingSharedURL() {
        pendingSharedURL = nil
    }

    /// Launch restore (2026-11-30): replace the empty library with
    /// the persisted one (OPML import) when there is one. Without this,
    /// an import vanished on the next launch even though the rows were in
    /// SwiftData. No-op when nothing was ever imported, so first launch
    /// stays empty — no fallback to sample data (there is none any more).
    @MainActor
    func restorePersistedLibrary(in context: ModelContext) {
        guard let library = Store.loadLibrary(in: context) else { return }
        collections = library.collections
        subscriptions = library.subscriptions
    }

    /// Full launch restore (2026-11-30, persistence fix): binds the
    /// ModelContext for later Store writes, then restores library,
    /// saved papers, read ids, reading history, the download index
    /// (reconciled against the files actually on disk) and the cached
    /// Today list. Called once from ContentView.onAppear. Safe to call
    /// again (warm relaunch): the Today cache only fills an empty list,
    /// so a live refresh is never clobbered.
    @MainActor
    func restorePersistedState(in context: ModelContext) {
        modelContext = context
        restorePersistedLibrary(in: context)
        savedPapers = Store.fetchSavedPapers(in: context)
        readPaperIDs = Store.fetchReadPaperIDs(in: context)
        readingHistory = Array(loadReadingHistory().prefix(200))
        downloadedPaperIDs = loadDownloadedPaperIDs()
        reconcileDownloadedPaperIDs(in: context)
        restoreCachedTodayPapers(in: context)
        // Subscription sync (2026-11-30, C group): push local changes
        // and pull remote ones when a backend is configured. Runs in the
        // background; a failure only sets `subscriptionSyncError` and
        // never touches local data. Unconfigured backend means local
        // RSS mode: nothing to sync, silently skipped.
        Task { await syncSubscriptionsIfConfigured() }
    }

    /// Whether a paper has been opened in the Reader. Backed by the
    /// same `readPaperIDs` set `recordRead` maintains (restored from
    /// StoredPaper.isRead at launch), so the greyed-read styling in
    /// PaperRowView always agrees with the unread-count bookkeeping.
    func isRead(_ paper: Paper) -> Bool {
        readPaperIDs.contains(paper.id)
    }

    /// One bidirectional subscription sync round (Store
    /// `syncSubscriptions`: push local changes, then pull remote ones).
    /// No-op when no backend is configured or no ModelContext is bound
    /// yet. On success reloads the in-memory subscription list when
    /// anything changed remotely and clears the sync error; on failure
    /// keeps local data verbatim and records a Chinese reason for the
    /// Today banner — the failure is retried on the next refresh, never
    /// by deleting local rows.
    @MainActor
    func syncSubscriptionsIfConfigured() async {
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              let context = modelContext else { return }
        do {
            let report = try await Store.syncSubscriptions(baseURLString: backendBaseURL, in: context)
            subscriptionSyncError = nil
            if report.pulled > 0 || report.pushed > 0 {
                subscriptions = Store.fetchSubscriptions(in: context)
            }
        } catch {
            subscriptionSyncError = "订阅同步失败（\(error.userFacingMessage)）：本地订阅未丢失，下次联网时重试。"
        }
    }

    /// Surfaces a sync failure through Today's failure banner when the
    /// paper refresh itself has nothing else to report. Called at the
    /// exits of `refreshToday`; never overwrites a paper-refresh reason.
    private func surfaceSyncErrorIfNeeded() {
        if subscriptionSyncError != nil, lastRefreshError == nil {
            lastRefreshError = subscriptionSyncError
        }
    }

    /// Cold-start Today: show the last fetched papers immediately, then
    /// let TodayView's on-appear refresh replace them in the background.
    /// Only fills an empty list, and only with rows cached within the
    /// last 24 hours — older cache is stale and stays hidden.
    @MainActor
    private func restoreCachedTodayPapers(in context: ModelContext) {
        guard todayPapers.isEmpty else { return }
        todayPapers = Store.fetchCachedTodayPapers(maxAge: Self.todayCacheMaxAge, in: context)
    }

    /// Reconciles the persisted download index with the PDF files actually
    /// in Documents (filenames follow ReaderView's rule:
    /// normalisedTitle(title) + ".pdf"):
    /// - a file whose index entry was lost (UserDefaults wiped, or
    ///   downloaded before this version) is re-indexed from its filename,
    ///   so the offline list never wrongly reports empty;
    /// - an entry whose file is gone is dropped, so the offline list never
    ///   claims a paper that is not on disk.
    /// Entries for papers no longer in the store are kept: without the
    /// title their filename cannot be computed, so absence cannot be proven.
    @MainActor
    private func reconcileDownloadedPaperIDs(in context: ModelContext) {
        guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else { return }
        let files = (try? FileManager.default.contentsOfDirectory(at: documents, includingPropertiesForKeys: nil)) ?? []
        let pdfNames = Set(files.filter { $0.pathExtension.lowercased() == "pdf" }.map(\.lastPathComponent))
        let knownPapers = Store.fetchPapers(in: context)
        var ids = downloadedPaperIDs
        for paper in knownPapers where pdfNames.contains(Deduplication.normalisedTitle(paper.title) + ".pdf") {
            ids.insert(paper.id)
        }
        for paper in knownPapers where ids.contains(paper.id) {
            if !pdfNames.contains(Deduplication.normalisedTitle(paper.title) + ".pdf") {
                ids.remove(paper.id)
            }
        }
        downloadedPaperIDs = ids
    }

    // MARK: - Reading history / download index (UserDefaults JSON)

    private func persistReadingHistory() {
        guard let data = try? JSONEncoder().encode(readingHistory) else { return }
        UserDefaults.standard.set(data, forKey: Self.readingHistoryKey)
    }

    private func loadReadingHistory() -> [ReadingHistoryEntry] {
        guard let data = UserDefaults.standard.data(forKey: Self.readingHistoryKey),
              let entries = try? JSONDecoder().decode([ReadingHistoryEntry].self, from: data) else { return [] }
        return entries
    }

    private func persistDownloadedPaperIDs() {
        guard let data = try? JSONEncoder().encode(Array(_downloadedPaperIDs)) else { return }
        UserDefaults.standard.set(data, forKey: Self.downloadedPaperIDsKey)
    }

    private func loadDownloadedPaperIDs() -> Set<String> {
        guard let data = UserDefaults.standard.data(forKey: Self.downloadedPaperIDsKey),
              let ids = try? JSONDecoder().decode([String].self, from: data) else { return [] }
        return Set(ids)
    }

    /// Refresh from real subscriptions only. Never invents papers.
    /// 无订阅时直接返回，保持空白；后端已配置时走 APIClient.fetchToday()，
    /// 后端失败时回退本地 RSS 直拉（不再直接 return）；否则本地 RSS 直拉
    /// 各订阅的 feedURL；拉不到（失败或全部为空）就保持现有内容——出厂为
    /// 空即保持空，不编数据，不伪造刷新时间——但把原因写进
    /// `lastRefreshError`，Today 的空状态会显示它。
    ///
    /// 未读规则：只有去重后真正新增的论文才累加 unreadCount（与已缓存
    /// 的论文 id 比对，重拉不重复计）。本地拉取按订阅精确归属；后端
    /// 日报没有分订阅 id，按 paper.source（订阅标题）归属，匹配不上
    /// 标题的不计入任何订阅。
    ///
    /// 更新频率规则（最小可用）：hourly / daily / alternateDays / weekly
    /// 每次刷新都拉——本版本没有定时调度器，weekly 不做 7 天门禁；
    /// manual 的订阅只在用户手动刷新时拉（force: true，即下拉刷新、
    /// OPML 导入后、AddFeed 添加后），自动刷新（Today 出现时的
    /// refreshToday()）跳过它们。
    ///
    /// - Parameter force: true 跳过 5 分钟节流（下拉刷新、OPML 导入后、
    ///   AddFeed 添加后用），并包含 manual 订阅；false 时 5 分钟内已成功
    ///   刷新过且已有论文就跳过，todayPapers 为空时不节流（空状态每次
    ///   出现都应重试）。
    @MainActor
    func refreshToday(force: Bool = false) async {
        guard !isRefreshing else { return }
        guard !subscriptions.isEmpty else {
            lastRefreshError = nil
            return
        }
        if !force, !todayPapers.isEmpty,
           let last = lastRefreshDate, Date().timeIntervalSince(last) < 5 * 60 {
            return
        }
        isRefreshing = true
        defer { isRefreshing = false }
        // Subscription sync first: local edits/deletes go up and remote
        // wins come down before the paper pull, so the refresh works on
        // the merged subscription list. A sync failure never blocks the
        // paper refresh — local subscriptions are still pulled — and is
        // surfaced through the failure banner at the exits below.
        await syncSubscriptionsIfConfigured()
        if !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            do {
                let digest = try await APIClient(baseURLString: backendBaseURL).fetchToday()
                if digest.papers.isEmpty {
                    lastRefreshError = "后端本次未返回任何论文。"
                } else {
                    ingestBackendDigest(digest.papers)
                    lastRefreshDate = Date()
                    lastRefreshError = nil
                    publishTodayDigest()
                }
            } catch {
                // 后端失败不再直接 return：回退本地 RSS 直拉；本地也拉空
                // 时原因里会同时写清后端失败与本地各源的情况。
                await refreshLocally(backendFailure: error.userFacingMessage, includeManual: force)
            }
            surfaceSyncErrorIfNeeded()
            return
        }
        await refreshLocally(includeManual: force)
        surfaceSyncErrorIfNeeded()
    }

    /// Backend digest intake: caches the papers (Today cache for cold
    /// start) and bumps unread counts for genuinely new papers, attributed
    /// by paper.source == subscription title — the digest carries no
    /// per-feed id, and this is the same key recordRead uses to decrement.
    @MainActor
    private func ingestBackendDigest(_ papers: [Paper]) {
        var knownIDs = Set(todayPapers.map(\.id))
        if let context = modelContext { knownIDs.formUnion(Store.fetchPaperIDs(in: context)) }
        let fresh = Deduplication.deduplicate(papers)
        let newPapers = fresh.filter { !knownIDs.contains($0.id) }
        var updated = subscriptions
        for paper in newPapers {
            if let index = updated.firstIndex(where: { $0.title == paper.source }) {
                updated[index].unreadCount += 1
            }
        }
        subscriptions = updated
        if let context = modelContext {
            Store.updateSubscriptions(updated, in: context)
            Store.upsertPapers(fresh, in: context)
        }
        // Keep the backend's own order: it is already deduplicated and
        // ranked server-side; the local path sorts, this one does not.
        todayPapers = papers
    }

    /// Local RSS pull of every non-paused subscription that has a feedURL.
    /// Paused subscriptions and tracker-only ones (DOI/keyword, no feedURL)
    /// are skipped, never counted as failures. Manual-frequency
    /// subscriptions are skipped unless `includeManual` (user-initiated
    /// refresh). Only replaces todayPapers when real papers came back, so
    /// a failed pull never wipes the digest. Every pull — empty or not —
    /// persists the subscriptions' new unread counts, lastCheckedAt and
    /// lastError, and caches the fetched papers for cold start.
    @MainActor
    private func refreshLocally(backendFailure: String? = nil, includeManual: Bool = false) async {
        let client = RSSClient()
        var all: [Paper] = []
        var failures: [String] = []
        var attempted = 0
        var skippedManual = 0
        // Ids already known before this pull: today's list + everything
        // cached. A paper counted once here is never counted again by a
        // later pull, even if another subscription also carries it.
        var knownIDs = Set(todayPapers.map(\.id))
        if let context = modelContext { knownIDs.formUnion(Store.fetchPaperIDs(in: context)) }
        var updated = subscriptions
        for index in updated.indices {
            guard !updated[index].isPaused, updated[index].feedURL != nil else { continue }
            if updated[index].updateFrequency == .manual, !includeManual {
                skippedManual += 1
                continue
            }
            attempted += 1
            let result = await client.fetchFeed(updated[index])
            let fresh = Deduplication.deduplicate(result.papers)
            let newPapers = fresh.filter { !knownIDs.contains($0.id) }
            if !newPapers.isEmpty {
                updated[index].unreadCount += newPapers.count
                knownIDs.formUnion(newPapers.map(\.id))
            }
            updated[index].lastCheckedAt = Date()
            // Only real failures become lastError: a healthy feed that
            // simply returned zero items is not an error.
            updated[index].lastError =
                (result.status == .active || result.status == .redirected) ? nil : result.error
            all.append(contentsOf: result.papers)
            // Only real failures are listed per source: a healthy feed
            // that simply returned zero items is not a failure.
            if let error = result.error,
               result.status != .active, result.status != .redirected {
                failures.append("\(updated[index].title)：\(error)")
            }
        }
        // The check happened even when nothing came back: persist the
        // counts / check times / errors either way.
        subscriptions = updated
        if let context = modelContext {
            Store.updateSubscriptions(updated, in: context)
            Store.upsertPapers(all, in: context)
        }
        let fetched = Deduplication.deduplicate(all)
            .sorted(by: { ($0.publishedAt ?? .distantPast) > ($1.publishedAt ?? .distantPast) })
        if !fetched.isEmpty {
            todayPapers = fetched
            lastRefreshDate = Date()
            lastRefreshError = failures.isEmpty
                ? nil
                : "部分订阅拉取失败：\(failures.joined(separator: "；"))。"
            publishTodayDigest()
            return
        }
        if attempted == 0, skippedManual > 0 {
            lastRefreshError = "有 \(skippedManual) 个订阅设为手动更新，本次自动刷新未拉取；下拉刷新即可拉取。"
            return
        }
        var reason = "已订阅 \(attempted) 个订阅，本次未拉到论文"
        if failures.isEmpty {
            reason += "：各订阅均未返回新论文。"
        } else {
            reason += "：\(failures.joined(separator: "；"))。"
        }
        if let backendFailure {
            reason = "后端拉取失败（\(backendFailure)），已回退本地拉取；\(reason)"
        }
        lastRefreshError = reason
    }

    /// Counts genuinely new papers fetched by a single-subscription pull
    /// (SubscriptionDetailView.load): same rule as refreshLocally — only
    /// papers not already known (today's list + cached rows) increment
    /// that subscription's unreadCount, and the fetched papers are cached
    /// via upsertPapers so opening one later finds its stored row.
    /// Without this, a detail-page pull bypassed the unread chain.
    @MainActor
    func ingestDetailPapers(_ papers: [Paper], for subscriptionID: UUID) {
        guard !papers.isEmpty else { return }
        var knownIDs = Set(todayPapers.map(\.id))
        if let context = modelContext { knownIDs.formUnion(Store.fetchPaperIDs(in: context)) }
        let fresh = Deduplication.deduplicate(papers)
        let newPapers = fresh.filter { !knownIDs.contains($0.id) }
        if let context = modelContext {
            Store.upsertPapers(fresh, in: context)
        }
        guard !newPapers.isEmpty,
              let index = subscriptions.firstIndex(where: { $0.id == subscriptionID }) else { return }
        subscriptions[index].unreadCount += newPapers.count
        if let context = modelContext {
            Store.updateSubscription(subscriptions[index], in: context)
        }
    }

    /// Publish today's digest to the App Group store the Today widget reads
    /// (see Core/SharedDigestStore). Guarded: nothing is published while
    /// there are no real papers — the widget keeps showing "暂无今日日报".
    /// 日报篇数由实际拉到的论文数决定，不设上下限。
    func publishTodayDigest() {
        guard !todayPapers.isEmpty,
              let top = todayPapers.first else { return }
        SharedDigestStore.publish(paperCount: todayPapers.count, topTitle: top.title)
    }

    /// Marks every subscription read: all unread counts to zero, persisted
    /// to SwiftData, and every stored paper flagged read so reopening one
    /// does not resurrect its count.
    @MainActor
    func markAllRead() {
        for index in subscriptions.indices {
            subscriptions[index].unreadCount = 0
        }
        if let context = modelContext {
            Store.updateSubscriptions(subscriptions, in: context)
            Store.markAllPapersRead(in: context)
            readPaperIDs.formUnion(Store.fetchPaperIDs(in: context))
        }
        readPaperIDs.formUnion(todayPapers.map(\.id))
        readPaperIDs.formUnion(savedPapers.map(\.id))
    }

    /// Toggles a bookmark. Saved state lives in StoredPaper.isSaved and
    /// is restored at launch; the in-memory list is only the working copy.
    /// 300ms 节流：连点两次不反复切换，第二次点按直接忽略。
    @ObservationIgnored private var lastToggleSavedAt = Date.distantPast
    @MainActor
    func toggleSaved(_ paper: Paper) {
        let now = Date()
        guard now.timeIntervalSince(lastToggleSavedAt) >= 0.3 else { return }
        lastToggleSavedAt = now
        let nowSaved: Bool
        if savedPapers.contains(where: { $0.id == paper.id }) {
            savedPapers.removeAll { $0.id == paper.id }
            nowSaved = false
        } else {
            savedPapers.append(paper)
            nowSaved = true
        }
        if let context = modelContext {
            Store.setPaperSaved(paper, isSaved: nowSaved, in: context)
        }
    }

    func isSaved(_ paper: Paper) -> Bool {
        savedPapers.contains { $0.id == paper.id }
    }

    /// Records a paper as opened in the Reader: prepends it to the reading
    /// history (persisted), flags the stored paper read, and — only the
    /// first time this paper is opened — decrements the owning
    /// subscription's unread count (never below 0). Ownership is by
    /// paper.source, the feed title RSSClient stamps on every paper;
    /// a paper whose source matches no subscription title (e.g. a backend
    /// paper from an unmatched provider) decrements nothing.
    @MainActor
    func recordRead(_ paper: Paper) {
        readingHistory.removeAll { $0.paperID == paper.id }
        readingHistory.insert(ReadingHistoryEntry(paperID: paper.id, title: paper.title, readAt: Date()), at: 0)
        readingHistory = Array(readingHistory.prefix(200))
        persistReadingHistory()
        let alreadyRead: Bool
        if let context = modelContext {
            // Stored truth wins on drift: returns true when the stored
            // row was already read (and inserts the row when missing,
            // so a paper opened from Search or a detail page is recorded
            // even if it was never cached).
            alreadyRead = Store.markPaperRead(paper, in: context)
        } else {
            alreadyRead = readPaperIDs.contains(paper.id)
        }
        readPaperIDs.insert(paper.id)
        guard !alreadyRead else { return }
        guard let index = subscriptions.firstIndex(where: { $0.title == paper.source }),
              subscriptions[index].unreadCount > 0 else { return }
        subscriptions[index].unreadCount -= 1
        if let context = modelContext {
            Store.updateSubscription(subscriptions[index], in: context)
        }
    }
}
