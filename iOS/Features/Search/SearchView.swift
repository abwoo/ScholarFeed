import SwiftUI

/// Search: local full-text search over the papers the app already holds
/// (today's digest + saved papers), ranked title > authors/journal >
/// abstract > keywords. No network search is faked: when the backend is
/// configured, the same query is also sent to /api/v1/search.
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

    private var savedSearches: [String] {
        get {
            (try? JSONDecoder().decode([String].self, from: savedSearchesData)) ?? []
        }
        nonmutating set {
            savedSearchesData = (try? JSONEncoder().encode(newValue)) ?? Data()
        }
    }

    private var corpus: [Paper] {
        Deduplication.deduplicate(appState.todayPapers + appState.savedPapers)
    }

    private var localResults: [SearchEngine.ScoredPaper] {
        SearchEngine.search(query, in: corpus)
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
                    if localResults.isEmpty && backendResults.isEmpty {
                        ContentUnavailableView.search(text: query)
                    } else {
                        Section("本地结果") {
                            ForEach(localResults) { scored in
                                Button { appState.selectedPaper = scored.paper } label: {
                                    PaperRowView(paper: scored.paper, isSaved: appState.isSaved(scored.paper))
                                }
                                .buttonStyle(.plain)
                                .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                                .listRowBackground(Color.clear)
                            }
                        }
                        if !backendResults.isEmpty {
                            Section("后端结果") {
                                ForEach(backendResults) { paper in
                                    Button { appState.selectedPaper = paper } label: {
                                        PaperRowView(paper: paper, isSaved: appState.isSaved(paper))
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
/// (today's digest + saved papers). Tapping a paper opens the Reader.
private struct SavedSearchResultsView: View {
    @Environment(AppState.self) private var appState
    var term: String

    private var results: [SearchEngine.ScoredPaper] {
        SearchEngine.search(term, in: Deduplication.deduplicate(appState.todayPapers + appState.savedPapers))
    }

    var body: some View {
        List {
            if results.isEmpty {
                ContentUnavailableView.search(text: term)
            } else {
                ForEach(results) { scored in
                    Button { appState.selectedPaper = scored.paper } label: {
                        PaperRowView(paper: scored.paper, isSaved: appState.isSaved(scored.paper))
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
