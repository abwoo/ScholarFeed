import Foundation

/// The "today digest" record shared between the main app and the Today
/// widget through the App Group (group.com.abwoo.scholarfeed — the same
/// group the Share Extension already uses for `pendingSharedURL`).
///
/// Written by the app after a refresh (`AppState.publishTodayDigest()`);
/// read by `TodayWidgetProvider.getTimeline()`. Only real data is ever
/// published: sample data stays labelled inside the app and never reaches
/// the widget. A record from a previous day is stale and reads as no data,
/// so the widget shows "暂无今日日报" instead of yesterday's papers.
enum SharedDigestStore {
    static let appGroupID = "group.com.abwoo.scholarfeed"

    private static let paperCountKey = "todayDigestPaperCount"
    private static let topTitleKey = "todayDigestTopTitle"
    private static let dateKey = "todayDigestDate"

    struct Digest: Sendable {
        var paperCount: Int
        var topTitle: String
        var date: Date
    }

    static func publish(paperCount: Int, topTitle: String, date: Date = Date()) {
        guard let defaults = UserDefaults(suiteName: appGroupID) else { return }
        defaults.set(paperCount, forKey: paperCountKey)
        defaults.set(topTitle, forKey: topTitleKey)
        defaults.set(date, forKey: dateKey)
    }

    /// Today's digest, or nil when nothing was published today (including
    /// when the stored record is from a previous day, or the count is 0).
    static func readToday() -> Digest? {
        guard let defaults = UserDefaults(suiteName: appGroupID),
              let date = defaults.object(forKey: dateKey) as? Date,
              Calendar.current.isDateInToday(date) else { return nil }
        let paperCount = defaults.integer(forKey: paperCountKey)
        guard paperCount > 0,
              let topTitle = defaults.string(forKey: topTitleKey),
              !topTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        else { return nil }
        return Digest(paperCount: paperCount, topTitle: topTitle, date: date)
    }
}
