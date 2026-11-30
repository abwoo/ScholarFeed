import SwiftUI

/// Today: the daily digest from the user's real subscriptions.
/// No sample data: empty until the user adds subscriptions or imports
/// OPML and a real refresh returns papers. The digest size is however
/// many papers the real fetch returned; the first 3 are marked
/// "worth a deep read". The deep-dive 3 get full treatment (logic chain,
/// methods, open resources) in the Reader; the rest get a compact summary.
/// AI filtering can be switched off in Settings; when off, nothing is
/// silently removed from this list.
struct TodayView: View {
    @Environment(AppState.self) private var appState
    @State private var isShowingSettings = false
    /// The partial-failure banner (non-empty state) is dismissible; a
    /// new refresh re-arms it so a fresh failure is not hidden by an
    /// old dismissal.
    @State private var isFailureBannerDismissed = false
    /// Scroll restore (2026-11-30, C group): the id of the last paper
    /// opened in the Reader. When the Reader sheet dismisses
    /// (`selectedPaper` returns to nil), the list scrolls back to this
    /// row instead of jumping to the top.
    @State private var lastOpenedPaperID: String?
    /// First auto-refresh loading state: the on-appear pull used to
    /// leave the empty state ("暂无今日论文") on screen with no sign
    /// anything was happening. While it runs, show a progress row
    /// instead — worded differently from the pull copy so the two
    /// states are distinguishable.
    @State private var isAutoRefreshing = false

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
            Group {
                if appState.todayPapers.isEmpty, isAutoRefreshing {
                    ProgressView("正在同步今日论文…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if appState.todayPapers.isEmpty {
                ContentUnavailableView {
                    Label("暂无今日论文", systemImage: "doc.text.magnifyingglass")
                } description: {
                    if !appState.subscriptions.isEmpty, let reason = appState.lastRefreshError {
                        Text(reason)
                    } else {
                        Text("还没有真实论文。去 Feeds 导入 OPML 或添加订阅，刷新后这里会显示真实论文。")
                    }
                } actions: {
                    if appState.subscriptions.isEmpty {
                        Button("去 Feeds 添加订阅") {
                            appState.selectedTab = .feeds
                        }
                        .buttonStyle(.borderedProminent)
                    } else {
                        Button("重试") {
                            Task { await appState.refreshToday(force: true) }
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(alignment: .leading, spacing: SFSpacing.sectionGap) {
                        // Partial failure, non-empty state: refreshToday
                        // only leaves `lastRefreshError` set while papers
                        // are showing when some sources failed (it is
                        // cleared on a fully successful pull), so a set
                        // value here means "some sources failed" — the
                        // per-source reasons come from the refresh itself.
                        // Previously this only ever surfaced in the empty
                        // state; a half-failed refresh looked fully fine.
                        if let failure = appState.lastRefreshError, !isFailureBannerDismissed {
                            HStack(alignment: .top, spacing: 8) {
                                Image(systemName: "exclamationmark.triangle")
                                    .foregroundStyle(.secondary)
                                Text(failure)
                                    .font(.subheadline)
                                Spacer()
                                Button {
                                    isFailureBannerDismissed = true
                                } label: {
                                    Image(systemName: "xmark")
                                        .foregroundStyle(.secondary)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel("关闭提示")
                            }
                            .padding(SFSpacing.cardPadding)
                            .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 12))
                        }
                        SectionHeaderView(
                            title: "今日",
                            subtitle: todaySubtitle
                        )
                        ReadLaterTodayEntryRow()
                        if !digest.deepDivePapers.isEmpty {
                            VStack(alignment: .leading, spacing: SFSpacing.itemGap) {
                                Text("值得精读")
                                    .font(.headline)
                                ForEach(digest.deepDivePapers) { paper in
                                    Button {
                                        lastOpenedPaperID = paper.id
                                        appState.selectedPaper = paper
                                    } label: {
                                        PaperRowView(paper: paper, isDeepDive: true, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                                    }
                                    .buttonStyle(.plain)
                                    .id(paper.id)
                                }
                            }
                        }
                        if !digest.remainingPapers.isEmpty {
                            VStack(alignment: .leading, spacing: SFSpacing.itemGap) {
                                Text("其余")
                                    .font(.headline)
                                ForEach(digest.remainingPapers) { paper in
                                    Button {
                                        lastOpenedPaperID = paper.id
                                        appState.selectedPaper = paper
                                    } label: {
                                        PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                                    }
                                    .buttonStyle(.plain)
                                    .id(paper.id)
                                }
                            }
                        }
                    }
                    .padding()
                }
                .refreshable {
                    await appState.refreshToday(force: true)
                }
                .onChange(of: appState.lastRefreshError) { _, _ in
                    // A fresh refresh (success clears the error, a new
                    // failure sets a new one) re-arms the banner.
                    isFailureBannerDismissed = false
                }
                .onChange(of: appState.selectedPaper) { _, newValue in
                    // Reader dismissed: scroll back to the paper that
                    // was opened instead of landing at the top. No
                    // animation: the list was already there underneath
                    // the sheet, so this is a restore, not a jump.
                    // No-op when the row is gone (list refreshed
                    // while reading) — scrollTo a missing id does
                    // nothing.
                    guard newValue == nil, let id = lastOpenedPaperID else { return }
                    proxy.scrollTo(id, anchor: .top)
                }
            }
            }
        }
            .navigationTitle("今日")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { appState.isShowingAddFeed = true } label: {
                        Label("添加订阅", systemImage: "plus")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { isShowingSettings = true } label: {
                        Label("设置", systemImage: "gearshape")
                    }
                }
            }
            .sheet(isPresented: $isShowingSettings) {
                SettingsView()
            }
            .task {
                // Auto-refresh on appear when there is nothing to show:
                // refresh used to live only under pull-to-refresh, so a
                // user who had just subscribed still saw "暂无今日论文".
                // Throttled inside refreshToday (5 min, skipped while empty).
                if appState.todayPapers.isEmpty {
                    isAutoRefreshing = true
                    await appState.refreshToday()
                    isAutoRefreshing = false
                }
            }
        }
    }

    private var todaySubtitle: String {
        let count = digest.papers.count
        let base = "\(SFDateFormatting.dateString(digest.date)) · \(count) 篇"
        if appState.hasRealData, let last = appState.lastRefreshDate {
            return base + " · 更新于 \(SFDateFormatting.relativeTimestamp(last))"
        }
        return base
    }
}
