import SwiftUI

/// Search: local full-text search over every paper the app already holds
/// (today's digest + saved papers + the papers behind the reading history,
/// deduplicated), ranked title > authors/journal > abstract > keywords.
/// No network search is faked: when the backend is configured, the same
/// query is also sent to /api/v1/search.
///
/// Saved searches are user-added only: nothing is pre-seeded. @AppStorage
/// cannot store an array, so the list is JSON-encoded into Data under the
/// `savedSearches` key (a plain `[String]` @AppStorage never persisted);
/// the list starts empty on a fresh install.
struct SearchView: View {
    @Environment(AppState.self) private var appState
    @AppStorage("savedSearches") private var savedSearchesData: Data = Data()
    @State private var query = ""
    @State private var backendResults: [Paper] = []
    @State private var backendError: String?
    @State private var filterID = ""
    @State private var sortOrder: SearchSort = .relevance

    private var savedSearches: [String] {
        get {
            (try? JSONDecoder().decode([String].self, from: savedSearchesData)) ?? []
        }
        nonmutating set {
            savedSearchesData = (try? JSONEncoder().encode(newValue)) ?? Data()
        }
    }

    private var corpus: [Paper] {
        searchCorpus(from: appState)
    }

    private var localResults: [SearchEngine.ScoredPaper] {
        sortedLocalResults(SearchEngine.search(query, in: corpus).filter { matchesFilter($0.paper) })
    }

    /// Backend results get the same source/collection filter; date sorts
    /// apply to them too, relevance keeps the backend's own order.
    private var filteredBackendResults: [Paper] {
        let filtered = backendResults.filter { matchesFilter($0) }
        switch sortOrder {
        case .relevance: return filtered
        case .newest: return filtered.sorted { ($0.publishedAt ?? .distantPast) > ($1.publishedAt ?? .distantPast) }
        case .oldest: return filtered.sorted { ($0.publishedAt ?? .distantFuture) < ($1.publishedAt ?? .distantFuture) }
        }
    }

    private func sortedLocalResults(_ results: [SearchEngine.ScoredPaper]) -> [SearchEngine.ScoredPaper] {
        switch sortOrder {
        case .relevance: return results
        case .newest: return results.sorted { ($0.paper.publishedAt ?? .distantPast) > ($1.paper.publishedAt ?? .distantPast) }
        case .oldest: return results.sorted { ($0.paper.publishedAt ?? .distantFuture) < ($1.paper.publishedAt ?? .distantFuture) }
        }
    }

    /// One Picker covers both axes: "c:<collection-UUID>" filters by the
    /// user-defined collection (分类) the paper's subscription belongs to,
    /// "s:<subscription title>" filters by a single subscription. A paper
    /// matches a collection when the subscription whose title equals the
    /// paper's source sits in that collection; papers from sources the app
    /// does not know (e.g. backend-only results) only match "全部来源".
    private var filterOptions: [(id: String, label: String)] {
        var options: [(id: String, label: String)] = [("", "全部来源")]
        options += appState.collections.map { ("c:\($0.id.uuidString)", "分类：\($0.name)") }
        options += appState.subscriptions.map { ("s:\($0.title)", "订阅：\($0.title)") }
        return options
    }

    private func matchesFilter(_ paper: Paper) -> Bool {
        if filterID.isEmpty { return true }
        if filterID.hasPrefix("c:") {
            guard let collectionID = UUID(uuidString: String(filterID.dropFirst(2))) else { return false }
            return appState.subscriptions.first { $0.title == paper.source }?.collectionID == collectionID
        }
        if filterID.hasPrefix("s:") {
            return paper.source == String(filterID.dropFirst(2))
        }
        return true
    }

    private var trimmedQuery: String {
        query.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var isQuerySaved: Bool {
        !trimmedQuery.isEmpty && savedSearches.contains(trimmedQuery)
    }

    var body: some View {
        NavigationStack {
            List {
                if query.isEmpty {
                    Section {
                        if savedSearches.isEmpty {
                            Text("还没有已保存的检索，在上方搜索后保存。")
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(savedSearches, id: \.self) { term in
                                NavigationLink(term) {
                                    SavedSearchResultsView(term: term)
                                }
                            }
                            .onDelete(perform: deleteSavedSearches)
                        }
                    } header: {
                        Text("已保存的检索")
                    } footer: {
                        Text("你保存过的搜索词，点一下直接搜。")
                    }
                } else {
                    if !isQuerySaved {
                        Section {
                            Button { saveCurrentQuery() } label: {
                                Label("保存此检索", systemImage: "bookmark")
                            }
                        }
                    }
                    Section {
                        Picker("筛选", selection: $filterID) {
                            ForEach(filterOptions, id: \.id) { option in
                                Text(option.label).tag(option.id)
                            }
                        }
                        .pickerStyle(.menu)
                        Picker("排序", selection: $sortOrder) {
                            ForEach(SearchSort.allCases, id: \.self) { sort in
                                Text(sort.displayName).tag(sort)
                            }
                        }
                        .pickerStyle(.menu)
                    }
                    if localResults.isEmpty && filteredBackendResults.isEmpty {
                        ContentUnavailableView.search(text: query)
                    } else {
                        Section("本地结果") {
                            ForEach(localResults) { scored in
                                Button { appState.selectedPaper = scored.paper } label: {
                                    PaperRowView(paper: scored.paper, isSaved: appState.isSaved(scored.paper), isRead: appState.isRead(scored.paper))
                                }
                                .buttonStyle(.plain)
                                .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                                .listRowBackground(Color.clear)
                            }
                        }
                        if !filteredBackendResults.isEmpty {
                            Section("后端结果") {
                                ForEach(filteredBackendResults) { paper in
                                    Button { appState.selectedPaper = paper } label: {
                                        PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                        }
                        if let backendError {
                            Section { Text(backendError).foregroundStyle(.secondary) }
                        }
                    }
                }
            }
            .navigationTitle("Search")
            .searchable(text: $query, prompt: "标题、作者、期刊、关键词")
            .onChange(of: query) { _, newValue in
                Task { await searchBackend(query: newValue) }
            }
        }
    }

    private func saveCurrentQuery() {
        guard !trimmedQuery.isEmpty, !savedSearches.contains(trimmedQuery) else { return }
        savedSearches.append(trimmedQuery)
        // Clear the query so the saved list becomes visible at once:
        // the section only shows while the search box is empty, and
        // without this the user never saw what they had just saved.
        query = ""
    }

    private func deleteSavedSearches(at offsets: IndexSet) {
        savedSearches.remove(atOffsets: offsets)
    }

    private func searchBackend(query: String) async {
        backendResults = []
        backendError = nil
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count >= 2 else { return }
        let client = APIClient(baseURLString: appState.backendBaseURL)
        guard client.isConfigured else { return } // local-only mode: no error shown
        do {
            backendResults = try await client.searchPapers(query: trimmed)
        } catch {
            backendError = error.localizedDescription
        }
    }
}

/// Results for one user-saved search term, run over the local corpus
/// (today's digest + saved papers + reading history). Tapping a paper opens the Reader.
private struct SavedSearchResultsView: View {
    @Environment(AppState.self) private var appState
    var term: String

    private var results: [SearchEngine.ScoredPaper] {
        SearchEngine.search(term, in: searchCorpus(from: appState))
    }

    var body: some View {
        List {
            if results.isEmpty {
                ContentUnavailableView.search(text: term)
            } else {
                ForEach(results) { scored in
                    Button { appState.selectedPaper = scored.paper } label: {
                        PaperRowView(paper: scored.paper, isSaved: appState.isSaved(scored.paper), isRead: appState.isRead(scored.paper))
                    }
                    .buttonStyle(.plain)
                    .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                    .listRowBackground(Color.clear)
                }
            }
        }
        .navigationTitle(term)
    }
}

/// Sort order for search results. Relevance is SearchEngine's own
/// title > authors/journal > abstract > keywords ranking; the date
/// orders re-sort that same result set.
enum SearchSort: String, CaseIterable {
    case relevance, newest, oldest

    var displayName: String {
        switch self {
        case .relevance: return "相关度"
        case .newest: return "日期倒序"
        case .oldest: return "日期正序"
        }
    }
}

/// The full local corpus: today's digest + saved papers + the papers
/// behind the reading history, deduplicated. History entries only store a
/// paperID and a title, so an entry whose paper is no longer in today's
/// digest or the saved list cannot be recovered as a Paper and is skipped
/// — the corpus never invents a paper from a bare history title.
func searchCorpus(from appState: AppState) -> [Paper] {
    let held = Deduplication.deduplicate(appState.todayPapers + appState.savedPapers)
    let historyPapers = appState.readingHistory.compactMap { entry in
        held.first { $0.id == entry.paperID }
    }
    return Deduplication.deduplicate(held + historyPapers)
}
