import SwiftUI

/// Today: the daily digest, 8-12 papers, first 3 marked "worth a deep read".
/// Per the monitor plan the deep-dive 3 get full treatment (logic chain,
/// methods, open resources) in the Reader; the rest get a compact summary.
/// AI filtering can be switched off in Settings; when off, nothing is
/// silently removed from this list.
struct TodayView: View {
    @Environment(AppState.self) private var appState
    @State private var isShowingSettings = false

    private var digest: DailyDigest {
        DailyDigest(
            id: UUID(),
            date: Date(),
            papers: appState.todayPapers,
            deepDivePaperIDs: Array(appState.todayPapers.prefix(3)).map(\.id)
        )
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: SFSpacing.sectionGap) {
                    if !appState.hasRealData {
                        SampleDataBanner()
                    }
                    SectionHeaderView(
                        title: "Today",
                        subtitle: todaySubtitle
                    )
                    if !digest.deepDivePapers.isEmpty {
                        VStack(alignment: .leading, spacing: SFSpacing.itemGap) {
                            Text("值得精读")
                                .font(.headline)
                            ForEach(digest.deepDivePapers) { paper in
                                Button { appState.selectedPaper = paper } label: {
                                    PaperRowView(paper: paper, isDeepDive: true, isSaved: appState.isSaved(paper))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    VStack(alignment: .leading, spacing: SFSpacing.itemGap) {
                        Text("其余")
                            .font(.headline)
                        ForEach(digest.remainingPapers) { paper in
                            Button { appState.selectedPaper = paper } label: {
                                PaperRowView(paper: paper, isSaved: appState.isSaved(paper))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .padding()
            }
            .navigationTitle("Today")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { appState.isShowingAddFeed = true } label: {
                        Label("Add Feed", systemImage: "plus")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { isShowingSettings = true } label: {
                        Label("Settings", systemImage: "gearshape")
                    }
                }
            }
            .refreshable {
                await appState.refreshToday()
            }
            .sheet(isPresented: $isShowingSettings) {
                SettingsView()
            }
        }
    }

    private var todaySubtitle: String {
        let formatter = DateFormatter()
        formatter.dateStyle = .long
        formatter.locale = Locale(identifier: "zh_CN")
        let count = digest.papers.count
        let base = "\(formatter.string(from: digest.date)) · \(count) 篇"
        if appState.hasRealData, let last = appState.lastRefreshDate {
            return base + " · 更新于 \(last, style: .time)"
        }
        return base
    }
}
