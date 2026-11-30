import SwiftUI

/// Subscription detail: the per-feed article list.
///
/// Root cause of "订阅点不进去、看不见内容": there was no detail page at
/// all — FeedsView's SubscriptionRow was a bare HStack with no
/// NavigationLink, and OPML import never triggered a pull. This view
/// closes the loop: it fetches the subscription's own feed on appear,
/// lists its articles (title / date / abstract), and tapping one opens
/// the Reader through `appState.selectedPaper` (the same sheet link
/// ContentView already wires). A failed or empty pull is shown with its
/// Chinese reason, never a silent blank list; a refresh button re-pulls.
struct SubscriptionDetailView: View {
    @Environment(AppState.self) private var appState
    var subscription: Subscription

    @State private var papers: [Paper] = []
    @State private var isLoading = false
    @State private var loadError: String?

    var body: some View {
        Group {
            if subscription.feedURL == nil {
                ContentUnavailableView {
                    Label("暂无订阅源", systemImage: "rss")
                } description: {
                    Text("该订阅暂无 RSS 地址，无法直接拉取文章。")
                }
            } else if isLoading && papers.isEmpty {
                ProgressView("正在拉取…")
            } else if let loadError, papers.isEmpty {
                ContentUnavailableView {
                    Label("拉取失败", systemImage: "exclamationmark.triangle")
                } description: {
                    Text(loadError)
                } actions: {
                    Button("重试") {
                        Task { await load() }
                    }
                    .buttonStyle(.borderedProminent)
                }
            } else if papers.isEmpty {
                ContentUnavailableView {
                    Label("暂无文章", systemImage: "doc.text")
                } description: {
                    Text("该源本次未返回任何文章。")
                } actions: {
                    Button("刷新") {
                        Task { await load() }
                    }
                    .buttonStyle(.bordered)
                }
            } else {
                List {
                    ForEach(papers) { paper in
                        Button {
                            appState.selectedPaper = paper
                        } label: {
                            PaperRowView(paper: paper, isSaved: appState.isSaved(paper))
                        }
                        .buttonStyle(.plain)
                        .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                        .listRowBackground(Color.clear)
                    }
                }
                .refreshable {
                    await load()
                }
            }
        }
        .navigationTitle(subscription.title)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("刷新") {
                    Task { await load() }
                }
                .disabled(isLoading)
            }
        }
        .task {
            await load()
        }
    }

    private func load() async {
        guard subscription.feedURL != nil else { return }
        isLoading = true
        defer { isLoading = false }
        let result = await RSSClient().fetchFeed(subscription)
        papers = result.papers
        loadError = result.error
    }
}
