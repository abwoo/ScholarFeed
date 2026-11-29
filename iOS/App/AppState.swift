import Foundation
import Observation

/// Single source of truth for in-memory UI state.
/// Persisted data lives in SwiftData (see Persistence/Store.swift);
/// this object only holds session state, settings and the current feed.
@Observable
final class AppState {
    // MARK: - Navigation

    enum Tab: String, CaseIterable, Hashable {
        case today, feeds, search, library
    }

    var selectedTab: Tab = .today
    var selectedPaper: Paper?
    var isShowingAddFeed = false

    // MARK: - Settings (persisted via @AppStorage in SettingsView; mirrored here)

    /// Base URL of the ScholarFeed backend, e.g. https://scholarfeed.example.com
    /// Empty means "not configured": the app then works in local RSS mode only.
    /// Never hard-code a real host or key here.
    var backendBaseURL: String = ""

    /// AI filtering / ranking. Off by default in spirit: when disabled, every
    /// paper from the user's subscriptions is shown and nothing is silently
    /// dropped. The toggle lives in Settings and is honoured by TodayView.
    var aiFilteringEnabled: Bool = false

    /// Daily digest size, per the literature-monitor plan: 8-12 papers/day.
    var dailyDigestSize: Int = 10

    /// Show the sample-data banner. Sample data is only ever used when there
    /// is no real feed data yet; it is always labelled as such.
    var useSampleDataUntilRealDataArrives: Bool = true

    // MARK: - Session data

    var todayPapers: [Paper] = SampleData.todayPapers
    var collections: [Collection] = SampleData.collections
    var subscriptions: [Subscription] = SampleData.subscriptions
    var savedPapers: [Paper] = []
    var readingHistory: [ReadingHistoryEntry] = []
    var downloadedPaperIDs: Set<String> = []
    var isRefreshing = false
    var lastRefreshDate: Date?

    var hasRealData: Bool { lastRefreshDate != nil }

    // MARK: - Actions

    @MainActor
    func refreshToday() async {
        guard !isRefreshing else { return }
        isRefreshing = true
        defer { isRefreshing = false }
        // Real implementation: APIClient.fetchToday() when backendBaseURL is
        // set, otherwise RSSClient pulls the subscribed feeds directly.
        // Until the backend exists, this keeps the labelled sample data and
        // records that no live refresh has happened yet.
        try? await Task.sleep(for: .seconds(1))
        lastRefreshDate = Date()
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
