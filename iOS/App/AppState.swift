import Foundation
import Observation
import SwiftData

/// Single source of truth for in-memory UI state.
/// Persisted data lives in SwiftData (see Persistence/Store.swift);
/// this object only holds session state, settings and the current feed.
/// 出厂空白：todayPapers、collections、subscriptions 初始值一律为空，
/// 无示例数据；只有用户添加订阅/导入 OPML 或真实拉取成功后才有内容。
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
    var downloadedPaperIDs: Set<String> = []
    var isRefreshing = false
    var lastRefreshDate: Date?

    /// 真实数据判断：有真实论文，或至少有用户添加的订阅。
    /// 不再用 lastRefreshDate == nil 当假数据标志——一次空拉取
    /// 不应把空白伪装成已有数据，也不应把有订阅无论文说成无数据。
    var hasRealData: Bool { !todayPapers.isEmpty || !subscriptions.isEmpty }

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

    /// Refresh from real subscriptions only. Never invents papers.
    /// 无订阅时直接返回，保持空白；后端已配置时走 APIClient.fetchToday()，
    /// 否则本地 RSS 直拉各订阅的 feedURL；拉不到（失败或全部为空）就
    /// 保持现有内容——出厂为空即保持空，不编数据，不伪造刷新时间。
    @MainActor
    func refreshToday() async {
        guard !isRefreshing else { return }
        guard !subscriptions.isEmpty else { return }
        isRefreshing = true
        defer { isRefreshing = false }
        if !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            do {
                let digest = try await APIClient(baseURLString: backendBaseURL).fetchToday()
                todayPapers = digest.papers
                lastRefreshDate = Date()
                publishTodayDigest()
            } catch {
                // 拉不到就保持现有内容，不编数据。
            }
            return
        }
        let client = RSSClient()
        var all: [Paper] = []
        for subscription in subscriptions {
            let result = await client.fetchFeed(subscription)
            all.append(contentsOf: result.papers)
        }
        let fetched = Deduplication.deduplicate(all)
            .sorted(by: { ($0.publishedAt ?? .distantPast) > ($1.publishedAt ?? .distantPast) })
        // 只在拉到真实论文时替换；一次全部拉空不清空已有真实论文，
        // 避免网络失败把日报抹掉；出厂为空时仍保持空。
        if !fetched.isEmpty {
            todayPapers = fetched
            lastRefreshDate = Date()
            publishTodayDigest()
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

    func toggleSaved(_ paper: Paper) {
        if savedPapers.contains(where: { $0.id == paper.id }) {
            savedPapers.removeAll { $0.id == paper.id }
        } else {
            savedPapers.append(paper)
        }
    }

    func isSaved(_ paper: Paper) -> Bool {
        savedPapers.contains { $0.id == paper.id }
    }

    func recordRead(_ paper: Paper) {
        readingHistory.removeAll { $0.paperID == paper.id }
        readingHistory.insert(ReadingHistoryEntry(paperID: paper.id, title: paper.title, readAt: Date()), at: 0)
        readingHistory = Array(readingHistory.prefix(200))
    }
}
