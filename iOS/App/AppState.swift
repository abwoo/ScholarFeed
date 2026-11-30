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

    /// Reason the last refresh came back empty, in Chinese (nil when the
    /// last refresh returned papers or nothing was attempted). Today shows
    /// this in its empty state when subscriptions exist, so a failed or
    /// empty pull is explained instead of a silent "暂无今日论文".
    var lastRefreshError: String?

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
    /// 后端失败时回退本地 RSS 直拉（不再直接 return）；否则本地 RSS 直拉
    /// 各订阅的 feedURL；拉不到（失败或全部为空）就保持现有内容——出厂为
    /// 空即保持空，不编数据，不伪造刷新时间——但把原因写进
    /// `lastRefreshError`，Today 的空状态会显示它。
    ///
    /// - Parameter force: true 跳过 5 分钟节流（下拉刷新、OPML 导入后、
    ///   AddFeed 添加后用）；false 时 5 分钟内已成功刷新过且已有论文就
    ///   跳过，todayPapers 为空时不节流（空状态每次出现都应重试）。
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
        if !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            do {
                let digest = try await APIClient(baseURLString: backendBaseURL).fetchToday()
                if digest.papers.isEmpty {
                    lastRefreshError = "后端本次未返回任何论文。"
                } else {
                    todayPapers = digest.papers
                    lastRefreshDate = Date()
                    lastRefreshError = nil
                    publishTodayDigest()
                }
            } catch {
                // 后端失败不再直接 return：回退本地 RSS 直拉；本地也拉空
                // 时原因里会同时写清后端失败与本地各源的情况。
                await refreshLocally(backendFailure: error.localizedDescription)
            }
            return
        }
        await refreshLocally()
    }

    /// Local RSS pull of every non-paused subscription that has a feedURL.
    /// Paused subscriptions and tracker-only ones (DOI/keyword, no feedURL)
    /// are skipped, never counted as failures. Only replaces todayPapers
    /// when real papers came back, so a failed pull never wipes the digest.
    private func refreshLocally(backendFailure: String? = nil) async {
        let client = RSSClient()
        var all: [Paper] = []
        var failures: [String] = []
        var attempted = 0
        for subscription in subscriptions {
            guard !subscription.isPaused, subscription.feedURL != nil else { continue }
            attempted += 1
            let result = await client.fetchFeed(subscription)
            all.append(contentsOf: result.papers)
            // Only real failures are listed per source: a healthy feed
            // that simply returned zero items is not a failure.
            if let error = result.error,
               result.status != .active, result.status != .redirected {
                failures.append("\(subscription.title)：\(error)")
            }
        }
        let fetched = Deduplication.deduplicate(all)
            .sorted(by: { ($0.publishedAt ?? .distantPast) > ($1.publishedAt ?? .distantPast) })
        if !fetched.isEmpty {
            todayPapers = fetched
            lastRefreshDate = Date()
            lastRefreshError = failures.isEmpty
                ? nil
                : "部分源拉取失败：\(failures.joined(separator: "；"))。"
            publishTodayDigest()
            return
        }
        var reason = "已订阅 \(attempted) 个源，本次未拉到论文"
        if failures.isEmpty {
            reason += "：各源均未返回新文章。"
        } else {
            reason += "：\(failures.joined(separator: "；"))。"
        }
        if let backendFailure {
            reason = "后端拉取失败（\(backendFailure)），已回退本地拉取；\(reason)"
        }
        lastRefreshError = reason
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
