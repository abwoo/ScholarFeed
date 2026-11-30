import WidgetKit
import SwiftUI

/// Today widget: the daily digest at a glance — date, paper count and the
/// top "worth a deep read" title. It reads the real shared store written by
/// the main app after each refresh (see Core/SharedDigestStore): when there
/// is no digest for today it says "暂无今日日报" instead of inventing papers
/// or claiming a sync is pending.
struct TodayWidgetProvider: TimelineProvider {
    func placeholder(in context: Context) -> TodayEntry {
        TodayEntry(date: Date(), paperCount: 10, topTitle: "今日日报", isSample: true)
    }

    func getSnapshot(in context: Context, completion: @escaping (TodayEntry) -> Void) {
        completion(entryFromSharedStore())
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<TodayEntry>) -> Void) {
        let entry = entryFromSharedStore()
        let next = Calendar.current.date(byAdding: .hour, value: 1, to: Date()) ?? Date()
        completion(Timeline(entries: [entry], policy: .after(next)))
    }

    /// One entry from the shared App Group store: today's real digest when
    /// the app published one, otherwise the explicit no-data state.
    private func entryFromSharedStore() -> TodayEntry {
        if let digest = SharedDigestStore.readToday() {
            return TodayEntry(date: digest.date, paperCount: digest.paperCount,
                              topTitle: digest.topTitle, isSample: false)
        }
        return TodayEntry(date: Date(), paperCount: 0, topTitle: "暂无今日日报", isSample: false)
    }
}

struct TodayEntry: TimelineEntry {
    var date: Date
    var paperCount: Int
    var topTitle: String
    var isSample: Bool
}

struct TodayWidgetView: View {
    var entry: TodayEntry

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("ScholarFeed · 今日")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            if entry.paperCount > 0 {
                Text(entry.topTitle)
                    .font(.headline)
                    .lineLimit(2)
                Text("\(entry.paperCount) 篇")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                Text(entry.topTitle)
                    .font(.headline)
                    .lineLimit(2)
            }
            if entry.isSample {
                Text("示例数据，非实时检索结果")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .containerBackground(.ultraThinMaterial, for: .widget)
    }
}

struct TodayWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "TodayWidget", provider: TodayWidgetProvider()) { entry in
            TodayWidgetView(entry: entry)
        }
        .configurationDisplayName("今日日报")
        .description("今日论文日报与值得精读的前 3 篇。")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

@main
struct ScholarFeedWidgetsBundle: WidgetBundle {
    var body: some Widget {
        TodayWidget()
    }
}
