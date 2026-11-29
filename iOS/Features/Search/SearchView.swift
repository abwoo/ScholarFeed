import SwiftUI

/// Search: local full-text search over the papers the app already holds
/// (today's digest + saved papers), ranked title > authors/journal >
/// abstract > keywords. No network search is faked: when the backend is
/// configured, the same query is also sent to /api/v1/search.
struct SearchView: View {
    @Environment(AppState.self) private var appState
    @State private var query = ""
    @State private var backendResults: [Paper] = []
    @State private var backendError: String?

    private var corpus: [Paper] {
        Deduplication.deduplicate(appState.todayPapers + appState.savedPapers)
    }

    private var localResults: [SearchEngine.ScoredPaper] {
        SearchEngine.search(query, in: corpus)
    }

    var body: some View {
        NavigationStack {
            List {
                if query.isEmpty {
                    Section("常用检索") {
                        ForEach(SampleData.keywordClusters) { cluster in
                            NavigationLink(cluster.name) {
                                KeywordClusterView(cluster: cluster)
                            }
                        }
                    }
                    Section("提示") {
                        Text("支持标题、作者、期刊、摘要与关键词检索。")
                            .foregroundStyle(.secondary)
                    }
                } else if localResults.isEmpty && backendResults.isEmpty {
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
            .navigationTitle("Search")
            .searchable(text: $query, prompt: "标题、作者、期刊、关键词")
            .onChange(of: query) { _, newValue in
                Task { await searchBackend(query: newValue) }
            }
        }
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

/// One keyword cluster (8 clusters, 520 keywords in total). Tapping a
/// keyword runs it as a search over the local corpus.
private struct KeywordClusterView: View {
    @Environment(AppState.self) private var appState
    var cluster: KeywordCluster

    var body: some View {
        List {
            Section(cluster.name) {
                ForEach(cluster.keywords, id: \.self) { keyword in
                    NavigationLink(keyword) {
                        KeywordResultsView(keyword: keyword)
                    }
                }
            }
            Section {
                Text("完整关键词清单（520 个）由后端同步，见 literature-subscriptions/keywords.txt。")
                    .foregroundStyle(.secondary)
            }
        }
        .navigationTitle(cluster.name)
    }
}

private struct KeywordResultsView: View {
    @Environment(AppState.self) private var appState
    var keyword: String

    var body: some View {
        List {
            ForEach(SearchEngine.search(keyword, in: Deduplication.deduplicate(appState.todayPapers + appState.savedPapers))) { scored in
                Button { appState.selectedPaper = scored.paper } label: {
                    PaperRowView(paper: scored.paper, isSaved: appState.isSaved(scored.paper))
                }
                .buttonStyle(.plain)
            }
        }
        .navigationTitle(keyword)
    }
}
