import SwiftUI
import SwiftData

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
///
/// Editing lives here too: title, feed URL and collection can be changed
/// from the "编辑" sheet. The subscription id never changes — even when
/// the URL does (no re-deriving it from the new URL) — so existing
/// references stay valid; after a URL change the feed is re-pulled
/// immediately to verify the new address.
struct SubscriptionDetailView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @Environment(\.dismiss) private var dismiss
    var subscription: Subscription

    @State private var papers: [Paper] = []
    @State private var isLoading = false
    @State private var loadError: String?
    /// Scroll restore (2026-11-30, C group): the id of the last paper
    /// opened in the Reader. When the Reader sheet dismisses
    /// (`selectedPaper` returns to nil), the list scrolls back to this
    /// row instead of jumping to the top.
    @State private var lastOpenedPaperID: String?

    // MARK: - Edit sheet state

    @State private var isShowingEdit = false
    @State private var editTitle = ""
    @State private var editFeedURLString = ""
    @State private var editCollectionID: UUID? = nil
    @State private var editError: String?

    /// The live subscription from AppState (the one passed in is a
    /// snapshot taken when the row was built). Edits, pause toggles and
    /// pull stamps all land here, so the view re-renders with the new
    /// values instead of showing stale ones.
    private var current: Subscription {
        appState.subscriptions.first(where: { $0.id == subscription.id }) ?? subscription
    }

    var body: some View {
        Group {
            if current.feedURL == nil {
                ContentUnavailableView {
                    Label("暂无订阅源", systemImage: "rss")
                } description: {
                    Text("该订阅暂无 RSS 地址，无法直接拉取文章。可在编辑里补一个订阅地址，或删除该订阅。")
                } actions: {
                    Button("编辑订阅") { beginEdit() }
                        .buttonStyle(.borderedProminent)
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
                    Button(current.isPaused ? "恢复订阅" : "暂停订阅") {
                        togglePaused()
                    }
                    .buttonStyle(.bordered)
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
                ScrollViewReader { proxy in
                    List {
                        ForEach(papers) { paper in
                            Button {
                                lastOpenedPaperID = paper.id
                                appState.selectedPaper = paper
                            } label: {
                                PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                            }
                            .buttonStyle(.plain)
                            .id(paper.id)
                            .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                            .listRowBackground(Color.clear)
                        }
                    }
                    .refreshable {
                        await load()
                    }
                    .onChange(of: appState.selectedPaper) { _, newValue in
                        // Reader dismissed: scroll back to the paper that
                        // was opened. No-op when the row is gone (list
                        // re-pulled while reading) — scrollTo a missing
                        // id does nothing.
                        guard newValue == nil, let id = lastOpenedPaperID else { return }
                        proxy.scrollTo(id, anchor: .top)
                    }
                }
            }
        }
        .navigationTitle(current.title)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("刷新") {
                    Task { await load() }
                }
                .disabled(isLoading)
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("编辑订阅") { beginEdit() }
                    Button(current.isPaused ? "恢复订阅" : "暂停订阅") { togglePaused() }
                    Button("删除订阅", role: .destructive) { deleteSubscription() }
                } label: {
                    Label("更多", systemImage: "ellipsis.circle")
                }
            }
        }
        .sheet(isPresented: $isShowingEdit) {
            NavigationStack {
                Form {
                    Section("订阅") {
                        TextField("名称", text: $editTitle)
                        TextField("订阅地址", text: $editFeedURLString)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        Text("保存后立即重新拉取验证新地址。")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Section("分类") {
                        Picker("分类", selection: $editCollectionID) {
                            Text("未分组").tag(UUID?.none)
                            ForEach(appState.collections) { collection in
                                Text(collection.name).tag(UUID?.some(collection.id))
                            }
                        }
                        .pickerStyle(.menu)
                    }
                    if let editError {
                        Text(editError)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                .navigationTitle("编辑订阅")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("取消") { isShowingEdit = false }
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("保存") { saveEdit() }
                    }
                }
            }
        }
        .task {
            await load()
        }
    }

    private func load() async {
        let sub = current
        guard sub.feedURL != nil else { return }
        isLoading = true
        defer { isLoading = false }
        let result = await RSSClient().fetchFeed(sub)
        papers = result.papers
        loadError = result.error
        // New papers count toward this subscription's unread total (same
        // rule as the Today refresh), and the check stamp is persisted
        // via Store.updateSubscription — lastCheckedAt / lastError now
        // have StoredSubscription columns and survive relaunch.
        await appState.ingestDetailPapers(result.papers, for: sub.id)
        if let index = appState.subscriptions.firstIndex(where: { $0.id == sub.id }) {
            appState.subscriptions[index].lastCheckedAt = Date()
            appState.subscriptions[index].lastError = result.error
            if result.status != .awaitingEmail {
                appState.subscriptions[index].feedStatus = result.status
            }
            // `modelContext` from @Environment is non-optional; no
            // `if let` unwrap (that was a warning under Swift 6).
            Store.updateSubscription(appState.subscriptions[index], in: modelContext)
        }
    }

    // MARK: - Edit

    private func beginEdit() {
        editTitle = current.title
        editFeedURLString = current.feedURL?.absoluteString ?? ""
        editCollectionID = current.collectionID
        editError = nil
        isShowingEdit = true
    }

    private func saveEdit() {
        let title = editTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty else {
            editError = "名称不能为空。"
            return
        }
        let urlString = editFeedURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        let newFeedURL: URL?
        if urlString.isEmpty {
            newFeedURL = nil
        } else if let url = URL(string: urlString),
                  url.scheme == "http" || url.scheme == "https",
                  url.host != nil {
            newFeedURL = url
        } else {
            editError = "订阅地址无效：请输入以 http:// 或 https:// 开头的完整地址。"
            return
        }
        var updated = current
        let urlChanged = updated.feedURL != newFeedURL
        updated.title = title
        updated.feedURL = newFeedURL
        updated.collectionID = editCollectionID
        // The id is deliberately NOT re-derived from the new URL:
        // re-deriving would orphan the old id. Trade-off: the id no
        // longer equals uuid5(new URL), so re-importing an OPML file
        // that lists the new URL would create a second subscription.
        guard let index = appState.subscriptions.firstIndex(where: { $0.id == updated.id }) else {
            editError = "该订阅已不在列表中，无法保存。"
            return
        }
        appState.subscriptions[index] = updated
        Store.updateSubscription(updated, in: modelContext)
        isShowingEdit = false
        // Re-pull immediately to verify the new address; a failure
        // surfaces through loadError instead of a silent dead feed.
        if urlChanged {
            papers = []
            loadError = nil
            Task { await load() }
        }
    }

    // MARK: - Pause / delete (failure handling, never auto-delete)

    private func togglePaused() {
        guard let index = appState.subscriptions.firstIndex(where: { $0.id == current.id }) else { return }
        appState.subscriptions[index].isPaused.toggle()
        if appState.subscriptions[index].isPaused {
            appState.subscriptions[index].feedStatus = .paused
        }
        Store.updateSubscription(appState.subscriptions[index], in: modelContext)
    }

    /// Deletes the subscription from both memory and SwiftData, then
    /// pops the detail page. Only ever by explicit user action — a
    /// failing source is paused or deleted by the user, never removed
    /// automatically.
    private func deleteSubscription() {
        appState.subscriptions.removeAll { $0.id == current.id }
        Store.deleteSubscription(current.id, in: modelContext)
        dismiss()
    }
}
