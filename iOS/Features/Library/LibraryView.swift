import SwiftUI

/// Library: saved papers, reading history, offline PDFs, notes and tags.
/// Notes and highlights are stored in SwiftData (StoredHighlight);
/// tags are derived from the saved papers' own keywords — the app never
/// invents tags for a paper.
struct LibraryView: View {
    @Environment(AppState.self) private var appState

    private var topTags: [(tag: String, count: Int)] {
        var counts: [String: Int] = [:]
        for paper in appState.savedPapers {
            for keyword in paper.keywords { counts[keyword, default: 0] += 1 }
        }
        return counts.map { (tag: $0.key, count: $0.value) }.sorted { $0.count > $1.count }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("收藏") {
                    if appState.savedPapers.isEmpty {
                        Text("暂无收藏。在论文页点书签即可收藏。")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(appState.savedPapers) { paper in
                        Button { appState.selectedPaper = paper } label: {
                            PaperRowView(paper: paper, isSaved: true)
                        }
                        .buttonStyle(.plain)
                        .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                        .listRowBackground(Color.clear)
                    }
                }
                Section("离线 PDF") {
                    let downloaded = appState.savedPapers.filter { appState.downloadedPaperIDs.contains($0.id) }
                    if downloaded.isEmpty {
                        Text("暂无离线 PDF。在论文页下载后可离线阅读。")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(downloaded) { paper in
                        Label(paper.title, systemImage: "arrow.down.doc")
                            .lineLimit(2)
                    }
                }
                Section("标签") {
                    if topTags.isEmpty {
                        Text("收藏论文后按关键词自动生成标签。")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(topTags, id: \.tag) { item in
                        HStack {
                            Text(item.tag)
                            Spacer()
                            Text("\(item.count)").foregroundStyle(.secondary)
                        }
                    }
                }
                Section("阅读历史") {
                    if appState.readingHistory.isEmpty {
                        Text("暂无阅读记录。")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(appState.readingHistory) { entry in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(entry.title).lineLimit(2)
                            Text(entry.readAt, style: .date)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .navigationTitle("Library")
        }
    }
}
