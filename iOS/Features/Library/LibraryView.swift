import SwiftUI

/// Library: saved papers, reading history, offline PDFs, notes and tags.
/// Notes and highlights are stored in SwiftData (StoredHighlight);
/// tags are derived from the saved papers' own keywords — the app never
/// invents tags for a paper.
///
/// Each of the four sections is an entry row into a detail list; every
/// paper row in every detail list opens the Reader (via
/// `appState.selectedPaper`, presented by ContentView's `.sheet(item:)`).
struct LibraryView: View {
    @Environment(AppState.self) private var appState

    private var downloadedPapers: [Paper] {
        appState.savedPapers.filter { appState.downloadedPaperIDs.contains($0.id) }
    }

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
                    NavigationLink {
                        SavedPapersListView()
                    } label: {
                        LibraryEntryRow(title: "收藏的论文", systemImage: "bookmark", count: appState.savedPapers.count)
                    }
                }
                Section("离线 PDF") {
                    NavigationLink {
                        DownloadedPapersListView()
                    } label: {
                        LibraryEntryRow(title: "已下载 PDF 的论文", systemImage: "arrow.down.doc", count: downloadedPapers.count)
                    }
                }
                Section("标签") {
                    NavigationLink {
                        TagListView()
                    } label: {
                        LibraryEntryRow(title: "标签", systemImage: "tag", count: topTags.count)
                    }
                }
                Section("阅读历史") {
                    NavigationLink {
                        ReadingHistoryListView()
                    } label: {
                        LibraryEntryRow(title: "阅读历史", systemImage: "clock", count: appState.readingHistory.count)
                    }
                }
            }
            .navigationTitle("Library")
        }
    }
}

/// One entry row: label + count badge. The NavigationLink around it
/// carries the chevron and the tap target.
private struct LibraryEntryRow: View {
    var title: String
    var systemImage: String
    var count: Int

    var body: some View {
        HStack {
            Label(title, systemImage: systemImage)
            Spacer()
            Text("\(count)")
                .foregroundStyle(.secondary)
        }
    }
}

/// Shared paper-row list used by the detail pages: every row opens the
/// Reader via `appState.selectedPaper`.
private struct PaperListView: View {
    @Environment(AppState.self) private var appState
    var papers: [Paper]

    var body: some View {
        ForEach(papers) { paper in
            Button { appState.selectedPaper = paper } label: {
                PaperRowView(paper: paper, isSaved: appState.isSaved(paper))
            }
            .buttonStyle(.plain)
            .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
            .listRowBackground(Color.clear)
        }
    }
}

private struct SavedPapersListView: View {
    @Environment(AppState.self) private var appState

    var body: some View {
        List {
            if appState.savedPapers.isEmpty {
                Text("暂无收藏。在论文页点书签即可收藏。")
                    .foregroundStyle(.secondary)
            } else {
                PaperListView(papers: appState.savedPapers)
            }
        }
        .navigationTitle("收藏")
    }
}

private struct DownloadedPapersListView: View {
    @Environment(AppState.self) private var appState

    private var downloaded: [Paper] {
        appState.savedPapers.filter { appState.downloadedPaperIDs.contains($0.id) }
    }

    var body: some View {
        List {
            if downloaded.isEmpty {
                Text("暂无离线 PDF。在论文页下载后可离线阅读。")
                    .foregroundStyle(.secondary)
            } else {
                PaperListView(papers: downloaded)
            }
        }
        .navigationTitle("离线 PDF")
    }
}

private struct TagListView: View {
    @Environment(AppState.self) private var appState

    private var topTags: [(tag: String, count: Int)] {
        var counts: [String: Int] = [:]
        for paper in appState.savedPapers {
            for keyword in paper.keywords { counts[keyword, default: 0] += 1 }
        }
        return counts.map { (tag: $0.key, count: $0.value) }.sorted { $0.count > $1.count }
    }

    var body: some View {
        List {
            if topTags.isEmpty {
                Text("收藏论文后按关键词自动生成标签。")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(topTags, id: \.tag) { item in
                    NavigationLink {
                        TagPapersListView(tag: item.tag)
                    } label: {
                        HStack {
                            Text(item.tag)
                            Spacer()
                            Text("\(item.count)").foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .navigationTitle("标签")
    }
}

private struct TagPapersListView: View {
    @Environment(AppState.self) private var appState
    var tag: String

    private var papers: [Paper] {
        appState.savedPapers.filter { $0.keywords.contains(tag) }
    }

    var body: some View {
        List {
            if papers.isEmpty {
                Text("该标签下暂无论文。")
                    .foregroundStyle(.secondary)
            } else {
                PaperListView(papers: papers)
            }
        }
        .navigationTitle(tag)
    }
}

private struct ReadingHistoryListView: View {
    @Environment(AppState.self) private var appState

    private var sortedHistory: [ReadingHistoryEntry] {
        appState.readingHistory.sorted { $0.readAt > $1.readAt }
    }

    /// History entries only store a paperID; resolve it against the papers
    /// the app currently holds. Entries whose paper is no longer available
    /// still show their title and date, but have no Reader to open.
    private func paper(for entry: ReadingHistoryEntry) -> Paper? {
        Deduplication.deduplicate(appState.todayPapers + appState.savedPapers)
            .first { $0.id == entry.paperID }
    }

    var body: some View {
        List {
            if sortedHistory.isEmpty {
                Text("暂无阅读记录。")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(sortedHistory) { entry in
                    if let paper = paper(for: entry) {
                        Button { appState.selectedPaper = paper } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(entry.title).lineLimit(2)
                                Text(entry.readAt, style: .date)
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .buttonStyle(.plain)
                    } else {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(entry.title).lineLimit(2)
                            Text(entry.readAt, style: .date)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .navigationTitle("阅读历史")
    }
}
