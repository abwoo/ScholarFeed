import SwiftData
import SwiftUI

/// Library: saved papers, reading history, offline PDFs, notes and tags.
/// Notes and highlights are stored in SwiftData (StoredHighlight);
/// tags are the saved papers' own keywords — the app never invents tags
/// for a paper — and the user can add, rename and delete them (see
/// TagListView / SavedPapersListView). Deleting a tag only removes that
/// keyword from the papers that carry it; it never deletes a paper.
///
/// Offline PDFs are NOT trusted to the in-memory `downloadedPaperIDs`
/// set: on launch (and whenever an offline list appears) the Documents
/// directory is scanned and the index is rebuilt from the files that are
/// actually there, using the same `<normalisedTitle>.pdf` file name
/// ReaderView writes. `downloadedPaperIDs` is still updated on
/// download/delete as a live hint, but the scan is the source of truth.
///
/// Each of the four sections is an entry row into a detail list; every
/// paper row in every detail list opens the Reader (via
/// `appState.selectedPaper`, presented by ContentView's `.sheet(item:)`).
struct LibraryView: View {
    @Environment(AppState.self) private var appState
    @State private var scannedDownloadedIDs: Set<String> = []
    @Query(sort: [SortDescriptor(\StoredReadLater.addedAt, order: .reverse)])
    private var readLaterQueue: [StoredReadLater]

    private var downloadedPapers: [Paper] {
        searchCorpus(from: appState).filter { scannedDownloadedIDs.contains($0.id) }
    }

    private var topTags: [(tag: String, count: Int)] {
        LibraryTagHelpers.topTags(in: appState.savedPapers)
    }

    var body: some View {
        NavigationStack {
            List {
                if readLaterQueue.isEmpty && appState.savedPapers.isEmpty
                    && downloadedPapers.isEmpty && topTags.isEmpty
                    && appState.readingHistory.isEmpty {
                    Section {
                        Text("这里还是空的：去 Today 看论文，点书签收藏、点下载离线读，收藏和记录都会出现在这里。")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                }
                Section("稍后读") {
                    NavigationLink {
                        ReadLaterView()
                    } label: {
                        LibraryEntryRow(title: "稍后读", systemImage: "clock", count: readLaterQueue.count)
                    }
                }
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
                Section("Zotero") {
                    NavigationLink {
                        ZoteroSyncView()
                    } label: {
                        LibraryEntryRow(title: "Zotero 同步", systemImage: "arrow.left.arrow.right", count: 0) // 计数 0 即隐藏：Library 层没有 Zotero 同步计数来源，不编一个数。
                    }
                }
            }
            .navigationTitle("文库")
            .onAppear { rescanDownloads() }
        }
    }

    private func rescanDownloads() {
        scannedDownloadedIDs = LibraryOfflineScan.scanDownloadedIDs(
            knownPapers: searchCorpus(from: appState)).ids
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
            // 计数为 0 时不显示数字（与未读数角标一致）。
            if count > 0 {
                Text("\(count)")
                    .foregroundStyle(.secondary)
            }
        }
    }
}

// MARK: - Offline PDF scan (Documents is the source of truth)

/// File-name rule shared with ReaderView: a downloaded PDF lives at
/// Documents/<normalisedTitle>.pdf. Scanning rebuilds the download index
/// after a relaunch, when the in-memory `downloadedPaperIDs` set is empty.
enum LibraryOfflineScan {
    static func documentsDirectory() -> URL? {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
    }

    static func pdfFileName(for paper: Paper) -> String {
        Deduplication.normalisedTitle(paper.title) + ".pdf"
    }

    static func pdfURL(for paper: Paper) -> URL? {
        documentsDirectory()?.appendingPathComponent(pdfFileName(for: paper))
    }

    static func isDownloaded(_ paper: Paper) -> Bool {
        guard let url = pdfURL(for: paper) else { return false }
        return FileManager.default.fileExists(atPath: url.path)
    }

    /// Returns the IDs of the known papers that have a PDF on disk, plus
    /// how many orphaned PDFs exist (files with no matching known paper —
    /// e.g. the paper left today's digest and was never saved). Orphans
    /// are counted, never silently claimed as papers.
    static func scanDownloadedIDs(knownPapers: [Paper]) -> (ids: Set<String>, orphanCount: Int) {
        let knownFileNames = Set(knownPapers.map { pdfFileName(for: $0) })
        let ids = Set(knownPapers.filter { isDownloaded($0) }.map(\.id))
        let orphanCount: Int
        if let documents = documentsDirectory(),
           let files = try? FileManager.default.contentsOfDirectory(atPath: documents.path) {
            orphanCount = files.filter { $0.hasSuffix(".pdf") && !knownFileNames.contains($0) }.count
        } else {
            orphanCount = 0
        }
        return (ids, orphanCount)
    }

    /// Deletes the downloaded file and drops the ID from the in-memory
    /// index. Returns false when there was no file to delete.
    @discardableResult
    static func deleteDownloadedPDF(for paper: Paper, appState: AppState) -> Bool {
        guard let url = pdfURL(for: paper),
              FileManager.default.fileExists(atPath: url.path) else { return false }
        try? FileManager.default.removeItem(at: url)
        appState.downloadedPaperIDs.remove(paper.id)
        return true
    }
}

// MARK: - Tags (stored in Paper.keywords, no new model field)

/// Tag bookkeeping over the saved papers' keywords. Renaming rewrites the
/// keyword on every paper that carries it; deleting removes the keyword
/// from every paper that carries it and never touches the papers
/// themselves. Edits apply to `AppState.savedPapers` in memory — the same
/// session-only scope as saving itself, which has no Store persistence
/// yet; see the report for the persistence follow-up.
enum LibraryTagHelpers {
    static func topTags(in papers: [Paper]) -> [(tag: String, count: Int)] {
        var counts: [String: Int] = [:]
        for paper in papers {
            for keyword in paper.keywords { counts[keyword, default: 0] += 1 }
        }
        return counts.map { (tag: $0.key, count: $0.value) }.sorted { $0.count > $1.count }
    }

    static func updateSavedPaper(_ paperID: String, in appState: AppState, transform: (inout Paper) -> Void) {
        guard let index = appState.savedPapers.firstIndex(where: { $0.id == paperID }) else { return }
        var paper = appState.savedPapers[index]
        transform(&paper)
        appState.savedPapers[index] = paper
    }

    static func addTag(_ tag: String, to paper: Paper, in appState: AppState) {
        let trimmed = tag.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        updateSavedPaper(paper.id, in: appState) { paper in
            if !paper.keywords.contains(trimmed) { paper.keywords.append(trimmed) }
        }
    }

    static func removeTag(_ tag: String, from paper: Paper, in appState: AppState) {
        updateSavedPaper(paper.id, in: appState) { paper in
            paper.keywords.removeAll { $0 == tag }
        }
    }

    static func renameTag(_ old: String, to new: String, in appState: AppState) {
        let trimmed = new.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, trimmed != old else { return }
        for paper in appState.savedPapers where paper.keywords.contains(old) {
            updateSavedPaper(paper.id, in: appState) { paper in
                paper.keywords = paper.keywords.map { $0 == old ? trimmed : $0 }
                // Merging into an existing tag must not duplicate it.
                var seen = Set<String>()
                paper.keywords = paper.keywords.filter { seen.insert($0).inserted }
            }
        }
    }

    static func deleteTag(_ tag: String, in appState: AppState) {
        for paper in appState.savedPapers where paper.keywords.contains(tag) {
            removeTag(tag, from: paper, in: appState)
        }
    }
}

/// Shared paper-row list used by the detail pages: every row opens the
/// Reader via `appState.selectedPaper`.
private struct PaperListView: View {
    @Environment(AppState.self) private var appState
    var papers: [Paper]
    /// When set (offline list), a trailing swipe action deletes the
    /// downloaded file for that paper.
    var onDeleteDownloaded: ((Paper) -> Void)? = nil

    var body: some View {
        ForEach(papers) { paper in
            Button { appState.selectedPaper = paper } label: {
                PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
            }
            .buttonStyle(.plain)
            .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
            .listRowBackground(Color.clear)
            .ifLet(onDeleteDownloaded) { view, action in
                view.swipeActions(edge: .trailing, allowsFullSwipe: false) {
                    Button("删除文件", role: .destructive) { action(paper) }
                }
            }
        }
    }
}

private struct SavedPapersListView: View {
    @Environment(AppState.self) private var appState
    @State private var taggingPaper: Paper?
    @State private var newTagText = ""
    // Cross-paper compare (2026-11-30, second tier): pick 2–5 saved
    // papers, tap 对比, and a five-column table opens. Selection never
    // changes saved state — it only picks the papers to compare.
    @State private var isSelecting = false
    @State private var selectedPaperIDs = Set<String>()
    @State private var comparisonPapers: [Paper] = []
    @State private var isShowingComparison = false

    var body: some View {
        List {
            if isSelecting {
                Text("选 2–5 篇，点右下角的“对比”看一张五列表。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if appState.savedPapers.isEmpty {
                emptyStateView
            } else {
                ForEach(appState.savedPapers) { paper in
                    SavedPaperRowView(
                        paper: paper,
                        isSelecting: isSelecting,
                        isSelected: selectedPaperIDs.contains(paper.id),
                        isRead: appState.isRead(paper),
                        onTap: { handleRowTap(paper) },
                        onTag: { taggingPaper = paper; newTagText = "" }
                    )
                    .buttonStyle(.plain)
                    .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                    .listRowBackground(Color.clear)
                }
            }
        }
        .navigationTitle("收藏的论文")
        .toolbar { toolbarContent }
        .navigationDestination(isPresented: $isShowingComparison) {
            CompareTableView(papers: comparisonPapers, backendBaseURL: appState.backendBaseURL)
        }
        .alert("添加标签", isPresented: Binding(
            get: { taggingPaper != nil },
            set: { if !$0 { taggingPaper = nil } }
        )) {
            TextField("标签名", text: $newTagText)
            Button("添加") {
                if let paper = taggingPaper {
                    LibraryTagHelpers.addTag(newTagText, to: paper, in: appState)
                }
                taggingPaper = nil
            }
            Button("取消", role: .cancel) { taggingPaper = nil }
        } message: {
            if let paper = taggingPaper {
                Text("给“\(paper.title)”打标签，标签存在论文的关键词里。")
            }
        }
    }

    // MARK: - 拆出来的小块（Xcode 编译错修法）
    //
    // 原先整个 body 是一个表达式：List 里套空状态（含 actions）+
    // ForEach 里套 Button（动作闭包 + label 闭包 + 三元图标 + 三元颜色
    // + PaperRowView）再加 toolbar 与 alert，编译器在合理时间内推不出
    // 类型（LibraryView.swift:289）。拆成带明确类型的三块后每块都小，
    // 显示与交互不变。

    private var emptyStateView: some View {
        ContentUnavailableView {
            Label("暂无收藏", systemImage: "bookmark")
        } description: {
            Text("在论文页点书签即可收藏。")
        } actions: {
            Button("去 Today 看看") { appState.selectedTab = .today }
            Button("去 Feeds 看看") { appState.selectedTab = .feeds }
        }
    }

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Button(isSelecting ? "取消" : "选择") {
                isSelecting.toggle()
                if !isSelecting { selectedPaperIDs.removeAll() }
            }
            .disabled(appState.savedPapers.isEmpty)
        }
        if isSelecting {
            ToolbarItem(placement: .bottomBar) {
                Button("对比（\(selectedPaperIDs.count)）") {
                    comparisonPapers = appState.savedPapers.filter { selectedPaperIDs.contains($0.id) }
                    isShowingComparison = true
                }
                .disabled(!(2...5).contains(selectedPaperIDs.count))
            }
        }
    }

    private func handleRowTap(_ paper: Paper) {
        if isSelecting {
            if selectedPaperIDs.contains(paper.id) {
                selectedPaperIDs.remove(paper.id)
            } else {
                selectedPaperIDs.insert(paper.id)
            }
        } else {
            appState.selectedPaper = paper
        }
    }
}

/// 一行收藏论文（从 `SavedPapersListView.body` 里拆出来，单独成 struct
/// 后编译器逐块推断类型，不再超时；显示与交互与原来一致）。
private struct SavedPaperRowView: View {
    var paper: Paper
    var isSelecting: Bool
    var isSelected: Bool
    var isRead: Bool
    var onTap: () -> Void
    var onTag: () -> Void

    var body: some View {
        Button(action: onTap) {
            HStack {
                if isSelecting {
                    Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(isSelected ? .accent : .secondary)
                }
                PaperRowView(paper: paper, isSaved: true, isRead: isRead)
            }
        }
        .contextMenu {
            Button(action: onTag) {
                Label("添加标签…", systemImage: "tag")
            }
        }
    }
}

private struct DownloadedPapersListView: View {
    @Environment(AppState.self) private var appState
    @State private var scannedIDs: Set<String> = []
    @State private var orphanCount = 0
    @State private var paperPendingDeleteFile: Paper?

    private var downloaded: [Paper] {
        searchCorpus(from: appState).filter { scannedIDs.contains($0.id) }
    }

    var body: some View {
        List {
            if downloaded.isEmpty {
                ContentUnavailableView {
                    Label("暂无离线 PDF", systemImage: "arrow.down.doc")
                } description: {
                    Text("在论文页下载后可离线阅读。")
                } actions: {
                    Button("去 Today 看看") { appState.selectedTab = .today }
                    Button("去 Feeds 看看") { appState.selectedTab = .feeds }
                }
            } else {
                PaperListView(papers: downloaded) { paper in
                    paperPendingDeleteFile = paper
                }
                if orphanCount > 0 {
                    Text("另有 \(orphanCount) 个已下载文件无对应论文，未列出。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle("离线 PDF")
        .onAppear { rescan() }
        .confirmationDialog("删除已下载的 PDF？", isPresented: Binding(
            get: { paperPendingDeleteFile != nil },
            set: { if !$0 { paperPendingDeleteFile = nil } }
        ), presenting: paperPendingDeleteFile) { paper in
            Button("删除文件", role: .destructive) {
                LibraryOfflineScan.deleteDownloadedPDF(for: paper, appState: appState)
                rescan()
                paperPendingDeleteFile = nil
            }
            Button("取消", role: .cancel) { paperPendingDeleteFile = nil }
        } message: { paper in
            Text("只删本机下载的“\(paper.title)”PDF 文件，不删收藏，之后可重新下载。")
        }
    }

    private func rescan() {
        let result = LibraryOfflineScan.scanDownloadedIDs(knownPapers: searchCorpus(from: appState))
        scannedIDs = result.ids
        orphanCount = result.orphanCount
    }
}

private struct TagListView: View {
    @Environment(AppState.self) private var appState
    @State private var renamingTag: String?
    @State private var renameText = ""
    @State private var tagPendingDelete: String?

    private var topTags: [(tag: String, count: Int)] {
        LibraryTagHelpers.topTags(in: appState.savedPapers)
    }

    var body: some View {
        List {
            if topTags.isEmpty {
                ContentUnavailableView {
                    Label("暂无标签", systemImage: "tag")
                } description: {
                    Text("收藏论文后，在收藏列表长按论文即可添加标签。")
                } actions: {
                    Button("去 Today 看看") { appState.selectedTab = .today }
                    Button("去 Feeds 看看") { appState.selectedTab = .feeds }
                }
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
                    .contextMenu {
                        Button {
                            renamingTag = item.tag
                            renameText = item.tag
                        } label: {
                            Label("重命名…", systemImage: "pencil")
                        }
                    }
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        Button("删除标签", role: .destructive) {
                            tagPendingDelete = item.tag
                        }
                    }
                }
            }
        }
        .navigationTitle("标签")
        .confirmationDialog("删除标签？", isPresented: Binding(
            get: { tagPendingDelete != nil },
            set: { if !$0 { tagPendingDelete = nil } }
        ), presenting: tagPendingDelete) { tag in
            Button("删除标签", role: .destructive) {
                LibraryTagHelpers.deleteTag(tag, in: appState)
                tagPendingDelete = nil
            }
            Button("取消", role: .cancel) { tagPendingDelete = nil }
        } message: { tag in
            let count = appState.savedPapers.filter { $0.keywords.contains(tag) }.count
            Text("“\(tag)”下有 \(count) 篇论文。删除标签只去掉这些论文上的这个关键词，不删除论文。")
        }
        .alert("重命名标签", isPresented: Binding(
            get: { renamingTag != nil },
            set: { if !$0 { renamingTag = nil } }
        )) {
            TextField("新标签名", text: $renameText)
            Button("保存") {
                if let old = renamingTag {
                    LibraryTagHelpers.renameTag(old, to: renameText, in: appState)
                }
                renamingTag = nil
            }
            Button("取消", role: .cancel) { renamingTag = nil }
        } message: {
            Text("重命名会改掉所有带此标签的论文上的关键词，不会删除论文。")
        }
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
                ContentUnavailableView {
                    Label("该标签下暂无论文", systemImage: "tag")
                } description: {
                    Text("标签可能已被重命名或删除。")
                } actions: {
                    Button("去 Today 看看") { appState.selectedTab = .today }
                }
            } else {
                ForEach(papers) { paper in
                    Button { appState.selectedPaper = paper } label: {
                        PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                    }
                    .buttonStyle(.plain)
                    .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                    .listRowBackground(Color.clear)
                    .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                        Button("去掉标签", role: .destructive) {
                            LibraryTagHelpers.removeTag(tag, from: paper, in: appState)
                        }
                    }
                }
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
        searchCorpus(from: appState).first { $0.id == entry.paperID }
    }

    var body: some View {
        List {
            if sortedHistory.isEmpty {
                ContentUnavailableView {
                    Label("暂无阅读记录", systemImage: "clock")
                } description: {
                    Text("打开一篇论文后，这里会留下阅读记录。")
                } actions: {
                    Button("去 Today 看看") { appState.selectedTab = .today }
                    Button("去 Feeds 看看") { appState.selectedTab = .feeds }
                }
            } else {
                ForEach(sortedHistory) { entry in
                    if let paper = paper(for: entry) {
                        Button { appState.selectedPaper = paper } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(entry.title).lineLimit(2)
                                Text(SFDateFormatting.dateString(entry.readAt))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .buttonStyle(.plain)
                    } else {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(entry.title).lineLimit(2)
                            Text(SFDateFormatting.dateString(entry.readAt))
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

// MARK: - Small conditional-modifier helper (keeps PaperListView readable)

extension View {
    /// Applies `transform` only when `value` is non-nil. Used for the
    /// optional swipe-to-delete action on paper rows.
    @ViewBuilder
    func ifLet<T, Content: View>(_ value: T?, transform: (Self, T) -> Content) -> some View {
        if let value {
            transform(self, value)
        } else {
            self
        }
    }
}
