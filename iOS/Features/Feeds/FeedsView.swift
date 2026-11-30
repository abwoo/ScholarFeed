import SwiftUI
import SwiftData
import UniformTypeIdentifiers

/// Feeds: subscriptions grouped by Collection, filterable by source type,
/// with OPML import/export, health status, drag-to-reorder, pause and
/// per-feed update frequency. Collections are created by the user or
/// imported from their own OPML file; the app ships with no subscriptions.
struct FeedsView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @State private var selectedType: SourceType? = nil
    @State private var isImporting = false
    @State private var isExporting = false
    @State private var noticeTitle = "提示"
    @State private var noticeMessage: String?
    @State private var isCheckingHealth = false
    @State private var isShowingNewCollection = false
    @State private var newCollectionName = ""
    @State private var collectionToRename: Collection?
    @State private var renameCollectionName = ""
    @State private var collectionToDelete: Collection?

    /// Collapsed collection ids, persisted across launches. @AppStorage
    /// cannot store a Set (or an array) directly, so — like the saved
    /// searches in SearchView — the set is JSON-encoded into Data.
    @AppStorage("collapsedCollectionIDs") private var collapsedCollectionIDsData: Data = Data()

    private var collapsedCollectionIDs: Set<UUID> {
        get {
            (try? JSONDecoder().decode(Set<UUID>.self, from: collapsedCollectionIDsData)) ?? []
        }
        nonmutating set {
            collapsedCollectionIDsData = (try? JSONEncoder().encode(newValue)) ?? Data()
        }
    }

    /// OPML has no system-declared UTType on iOS:
    /// `UTType(filenameExtension: "opml")` returns nil, so the old
    /// importer only offered `.xml` and Files greyed out real .opml
    /// files — the "不支持导入" users saw on device. `.data` matches
    /// every file, so .opml files stay selectable; the extension is
    /// validated by hand in `importOPMLFile(at:)` with a specific
    /// message instead of a generic failure.
    private static let opmlImportContentTypes: [UTType] = [.data]

    /// Export writes a real .opml file: prefer a declared OPML type
    /// conforming to XML, fall back to .data (the defaultFilename still
    /// ends in .opml, so the file lands with the right extension).
    nonisolated static let opmlExportContentType: UTType =
        UTType(filenameExtension: "opml", conformingTo: .xml) ?? .data

    private var filteredSubscriptions: [Subscription] {
        guard let selectedType else { return appState.subscriptions }
        return appState.subscriptions.filter { $0.sourceType == selectedType }
    }

    var body: some View {
        NavigationStack {
            Group {
                if appState.subscriptions.isEmpty {
                    ContentUnavailableView {
                        Label("暂无订阅", systemImage: "rss")
                    } description: {
                        Text("导入你的 OPML 文件，或添加一个订阅源，开始接收文献。")
                    } actions: {
                        Button("导入 OPML") { isImporting = true }
                            .buttonStyle(.borderedProminent)
                        Button("添加订阅") { appState.isShowingAddFeed = true }
                            .buttonStyle(.bordered)
                    }
                } else {
                    List {
                        Section {
                            Button {
                                newCollectionName = ""
                                isShowingNewCollection = true
                            } label: {
                                Label("新建分类", systemImage: "plus")
                            }
                        }
                        Section("来源类型") {
                            Picker("来源类型", selection: $selectedType) {
                                Text("全部").tag(SourceType?.none)
                                ForEach(SourceType.allCases, id: \.self) { type in
                                    Text(type.displayName).tag(SourceType?.some(type))
                                }
                            }
                            .pickerStyle(.menu)
                        }
                        // Every collection renders its section, even when
                        // it currently holds no subscription: otherwise a
                        // freshly created (or just emptied) category is
                        // invisible and can neither be renamed nor deleted.
                        ForEach(sortedCollections, id: \.id) { collection in
                            let subs = filteredSubscriptions.filter { $0.collectionID == collection.id }
                            let isCollapsed = collapsedCollectionIDs.contains(collection.id)
                            Section(header: collectionHeader(collection, isCollapsed: isCollapsed)) {
                                // Collapsed sections hide their rows but keep
                                // the header, so an empty collection can still
                                // be collapsed, renamed or deleted.
                                if !isCollapsed {
                                    if subs.isEmpty {
                                        Text("该分类下暂无订阅")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    } else {
                                        ForEach(subs) { subscription in
                                            SubscriptionRow(subscription: subscription) {
                                                deleteSubscription(subscription)
                                            }
                                        }
                                        .onMove { source, destination in
                                            move(subscriptionIDs: subs.map(\.id), source: source, destination: destination)
                                        }
                                        .onDelete { offsets in
                                            deleteSubscriptions(at: offsets, in: subs)
                                        }
                                    }
                                }
                            }
                        }
                        .onMove(perform: moveCollections)
                        let ungrouped = filteredSubscriptions.filter { $0.collectionID == nil }
                        if !ungrouped.isEmpty {
                            Section("未分组") {
                                ForEach(ungrouped) { subscription in
                                    SubscriptionRow(subscription: subscription) {
                                        deleteSubscription(subscription)
                                    }
                                }
                                .onMove { source, destination in
                                    move(subscriptionIDs: ungrouped.map(\.id), source: source, destination: destination)
                                }
                                .onDelete { offsets in
                                    deleteSubscriptions(at: offsets, in: ungrouped)
                                }
                            }
                        }
                    }
                    .refreshable {
                        await appState.refreshToday(force: true)
                    }
                }
            }
            .navigationTitle("Feeds")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { isExporting = true } label: {
                        Label("导出 OPML", systemImage: "square.and.arrow.up")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { isImporting = true } label: {
                        Label("导入 OPML", systemImage: "square.and.arrow.down")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { Task { await checkHealth() } } label: {
                        // Text, not a bare shield icon: the old icon-only
                        // button left users guessing what it did.
                        // `.titleAndIcon` forces the label text to show in
                        // the toolbar instead of collapsing to the icon.
                        Label(isCheckingHealth ? "检查中…" : "检查订阅源", systemImage: "checkmark.shield")
                            .labelStyle(.titleAndIcon)
                    }
                    .disabled(isCheckingHealth)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { Task { await appState.refreshToday(force: true) } } label: {
                        Label(appState.isRefreshing ? "刷新中…" : "全部刷新", systemImage: "arrow.clockwise")
                    }
                    .disabled(appState.isRefreshing)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    EditButton()
                }
            }
            .fileImporter(isPresented: $isImporting, allowedContentTypes: Self.opmlImportContentTypes) { result in
                importOPML(result: result)
            }
            .fileExporter(isPresented: $isExporting, document: OPMLDocument(text: OPMLParser.export(collections: appState.collections, subscriptions: appState.subscriptions)), contentType: Self.opmlExportContentType, defaultFilename: "ScholarFeed.opml") { _ in }
            .alert(Text(noticeTitle), isPresented: Binding(get: { noticeMessage != nil }, set: { if !$0 { noticeMessage = nil } })) {
                Button("好", role: .cancel) { noticeMessage = nil }
            } message: {
                Text(noticeMessage ?? "")
            }
            .alert("新建分类", isPresented: $isShowingNewCollection) {
                TextField("分类名称", text: $newCollectionName)
                Button("创建") { createCollection() }
                Button("取消", role: .cancel) {}
            } message: {
                Text("输入新分类的名字。")
            }
            .alert("重命名分类", isPresented: Binding(get: { collectionToRename != nil }, set: { if !$0 { collectionToRename = nil } })) {
                TextField("分类名称", text: $renameCollectionName)
                Button("保存") { saveRename() }
                Button("取消", role: .cancel) { collectionToRename = nil }
            }
            .confirmationDialog("删除分类", isPresented: Binding(get: { collectionToDelete != nil }, set: { if !$0 { collectionToDelete = nil } }), presenting: collectionToDelete) { collection in
                Button("订阅移到未分类") { deleteCollection(collection, deleteSubscriptions: false) }
                Button("删除分类及订阅", role: .destructive) { deleteCollection(collection, deleteSubscriptions: true) }
                Button("取消", role: .cancel) {}
            } message: { collection in
                let count = appState.subscriptions.filter { $0.collectionID == collection.id }.count
                if count == 0 {
                    Text("“\(collection.name)”下没有订阅，删除后仅移除这个分类。")
                } else {
                    Text("“\(collection.name)”下有 \(count) 个订阅。移到未分类会保留订阅，只删除这个分类；删除分类及订阅会连同订阅一起删除。")
                }
            }
        }
    }

    private var sortedCollections: [Collection] {
        appState.collections.sorted { $0.sortOrder < $1.sortOrder }
    }

    // MARK: - Collection header (collapse / rename / delete)

    /// Tapping the name/chevron toggles the section; the ellipsis menu
    /// still holds rename/delete. The chevron points down when expanded
    /// and right when collapsed.
    private func collectionHeader(_ collection: Collection, isCollapsed: Bool) -> some View {
        HStack {
            Button {
                toggleCollapsed(collection)
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: isCollapsed ? "chevron.right" : "chevron.down")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    Text(collection.name)
                }
            }
            .buttonStyle(.plain)
            Spacer()
            Menu {
                Button("上移") { moveCollection(collection, by: -1) }
                    .disabled(isFirstCollection(collection))
                Button("下移") { moveCollection(collection, by: 1) }
                    .disabled(isLastCollection(collection))
                Button("重命名") { beginRename(collection) }
                Button("删除分类…", role: .destructive) { collectionToDelete = collection }
            } label: {
                Image(systemName: "ellipsis.circle")
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
        }
        .contextMenu {
            Button("上移") { moveCollection(collection, by: -1) }
                .disabled(isFirstCollection(collection))
            Button("下移") { moveCollection(collection, by: 1) }
                .disabled(isLastCollection(collection))
            Button("重命名") { beginRename(collection) }
            Button("删除分类…", role: .destructive) { collectionToDelete = collection }
        }
    }

    private func toggleCollapsed(_ collection: Collection) {
        var collapsed = collapsedCollectionIDs
        if collapsed.contains(collection.id) {
            collapsed.remove(collection.id)
        } else {
            collapsed.insert(collection.id)
        }
        collapsedCollectionIDs = collapsed
    }

    // MARK: - Collections: drag / menu reorder

    /// Drag-reorders the collection sections in edit mode (the `.onMove`
    /// on the collections `ForEach`). Writes the new order back into
    /// `sortOrder` and persists it via `Store.saveCollectionOrder`.
    private func moveCollections(source: IndexSet, destination: Int) {
        var ordered = sortedCollections
        ordered.move(fromOffsets: source, toOffset: destination)
        writeCollectionOrder(ordered)
    }

    /// Stepwise move from the section header menu — the reliable path if
    /// the List does not honour section dragging on a given iOS version
    /// (sections are not rows; `.onMove` on a section `ForEach` is
    /// best-effort and needs a device check).
    private func moveCollection(_ collection: Collection, by offset: Int) {
        var ordered = sortedCollections
        guard let from = ordered.firstIndex(where: { $0.id == collection.id }) else { return }
        let to = from + offset
        guard ordered.indices.contains(to) else { return }
        ordered.swapAt(from, to)
        writeCollectionOrder(ordered)
    }

    private func writeCollectionOrder(_ ordered: [Collection]) {
        for (index, collection) in ordered.enumerated() {
            if let i = appState.collections.firstIndex(where: { $0.id == collection.id }) {
                appState.collections[i].sortOrder = index
            }
        }
        Store.saveCollectionOrder(appState.collections, in: modelContext)
    }

    private func isFirstCollection(_ collection: Collection) -> Bool {
        sortedCollections.first?.id == collection.id
    }

    private func isLastCollection(_ collection: Collection) -> Bool {
        sortedCollections.last?.id == collection.id
    }

    // MARK: - Collections: create / rename / delete

    private func createCollection() {
        let name = newCollectionName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else {
            showNotice(title: "提示", message: "分类名称不能为空。")
            return
        }
        guard !appState.collections.contains(where: { $0.name.lowercased() == name.lowercased() }) else {
            showNotice(title: "提示", message: "已有同名分类“\(name)”，请换一个名字。")
            return
        }
        let collection = Collection(name: name, sortOrder: (appState.collections.map(\.sortOrder).max() ?? -1) + 1)
        appState.collections.append(collection)
        Store.upsertCollections([collection], in: modelContext)
    }

    private func beginRename(_ collection: Collection) {
        collectionToRename = collection
        renameCollectionName = collection.name
    }

    private func saveRename() {
        guard let collection = collectionToRename else { return }
        let name = renameCollectionName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else {
            showNotice(title: "提示", message: "分类名称不能为空。")
            return
        }
        guard !appState.collections.contains(where: { $0.id != collection.id && $0.name.lowercased() == name.lowercased() }) else {
            showNotice(title: "提示", message: "已有同名分类“\(name)”，请换一个名字。")
            return
        }
        collectionToRename = nil
        guard name != collection.name else { return }
        if let index = appState.collections.firstIndex(where: { $0.id == collection.id }) {
            appState.collections[index].name = name
        }
        Store.renameCollection(collection.id, to: name, in: modelContext)
    }

    /// Deletes a collection. Never silent about its subscriptions: the
    /// user picks in the confirmation dialog whether they move to
    /// "未分类" (kept) or are deleted together with the group. Both the
    /// in-memory state and SwiftData are updated, in that order.
    private func deleteCollection(_ collection: Collection, deleteSubscriptions: Bool) {
        let subs = appState.subscriptions.filter { $0.collectionID == collection.id }
        if deleteSubscriptions {
            let ids = subs.map(\.id)
            appState.subscriptions.removeAll { ids.contains($0.id) }
            Store.deleteSubscriptions(ids, in: modelContext)
        } else {
            var moved: [Subscription] = []
            for sub in subs {
                if let index = appState.subscriptions.firstIndex(where: { $0.id == sub.id }) {
                    appState.subscriptions[index].collectionID = nil
                    moved.append(appState.subscriptions[index])
                }
            }
            Store.updateSubscriptions(moved, in: modelContext)
        }
        appState.collections.removeAll { $0.id == collection.id }
        Store.deleteCollection(collection.id, in: modelContext)
        collectionToDelete = nil
    }

    // MARK: - Subscriptions: move / delete

    private func move(subscriptionIDs: [UUID], source: IndexSet, destination: Int) {
        // Reorder within the app's master list, preserving other sections.
        var all = appState.subscriptions
        var sectionItems = subscriptionIDs.compactMap { id in all.first(where: { $0.id == id }) }
        sectionItems.move(fromOffsets: source, toOffset: destination)
        var index = 0
        for i in all.indices where subscriptionIDs.contains(all[i].id) {
            all[i] = sectionItems[index]
            index += 1
        }
        appState.subscriptions = all
        Store.saveSubscriptionOrder(all, in: modelContext)
    }

    /// Deletes one subscription from BOTH the in-memory list and
    /// SwiftData. Memory-only deletion is what made deleted
    /// subscriptions reappear after relaunch.
    private func deleteSubscription(_ subscription: Subscription) {
        appState.subscriptions.removeAll { $0.id == subscription.id }
        Store.deleteSubscription(subscription.id, in: modelContext)
    }

    private func deleteSubscriptions(at offsets: IndexSet, in sectionSubs: [Subscription]) {
        for index in offsets {
            deleteSubscription(sectionSubs[index])
        }
    }

    // MARK: - OPML import

    private func importOPML(result: Result<URL, Error>) {
        switch result {
        case .failure(let error):
            showNotice(title: "导入结果", message: "未能读取所选文件：\(error.localizedDescription)")
        case .success(let url):
            importOPMLFile(at: url)
        }
    }

    private func importOPMLFile(at url: URL) {
        // Files picked from the document picker live outside the sandbox:
        // without the security-scoped access dance, `Data(contentsOf:)`
        // fails on a real device and the user only saw a generic
        // "不支持导入". The access is balanced with `defer` so it is
        // always released, including on early returns below.
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }

        // The picker was opened with `.data` (see opmlImportContentTypes),
        // so any file could be picked; the extension is checked here,
        // with a message that names the actual problem.
        let ext = url.pathExtension.lowercased()
        guard ext == "opml" || ext == "xml" else {
            showNotice(title: "导入结果", message: "不是 OPML 文件：请选择扩展名为 .opml 或 .xml 的文件。你选的是“\(url.lastPathComponent)”。")
            return
        }

        let data: Data
        do {
            data = try Data(contentsOf: url)
        } catch {
            showNotice(title: "导入结果", message: "读取文件失败：\(error.localizedDescription)请确认文件没有被移走或损坏，再重新选择。")
            return
        }
        guard !data.isEmpty else {
            showNotice(title: "导入结果", message: "这个文件是空的，里面没有任何内容。")
            return
        }

        do {
            let document = try OPMLParser.parseDocument(data)
            let (collections, subscriptions) = OPMLParser.subscriptions(from: document.feeds, categories: document.categories)
            // Merge, don't replace: re-importing the same file must be
            // a no-op (stable ids dedup on both sides), and importing
            // a second file must keep the first file's groups.
            // Persist both halves: subscriptions were already stored
            // via Store.upsertSubscriptions, but collections lived
            // in-memory only until StoredCollection landed (2026-11-30).
            let newCollections = collections.filter { c in !appState.collections.contains(where: { $0.id == c.id }) }
            let newSubscriptions = subscriptions.filter { s in !appState.subscriptions.contains(where: { $0.id == s.id }) }
            appState.collections += newCollections
            appState.subscriptions += newSubscriptions
            Store.upsertCollections(collections, in: modelContext)
            Store.upsertSubscriptions(subscriptions, in: modelContext)
            showNotice(title: "导入结果", message: "已导入 \(newSubscriptions.count) 个订阅，\(newCollections.count) 个分组。")
            // Import alone used to never pull anything: the new
            // subscriptions sat there with no papers until the user
            // happened to pull-to-refresh on Today. Pull once now.
            if !newSubscriptions.isEmpty {
                Task { await appState.refreshToday(force: true) }
            }
        } catch let error as OPMLParser.OPMLError {
            switch error {
            case .noFeedsFound:
                showNotice(title: "导入结果", message: "这个文件里没有找到任何订阅或分组（0 条）。请确认它是一个包含订阅源或分类的 OPML 文件。")
            case .invalidXML(let detail):
                showNotice(title: "导入结果", message: "XML 解析失败，这个文件不是有效的 OPML：\(detail)")
            }
        } catch {
            showNotice(title: "导入结果", message: "导入失败：\(error.localizedDescription)")
        }
    }

    // MARK: - Health check

    private func checkHealth() async {
        isCheckingHealth = true
        defer { isCheckingHealth = false }
        guard !appState.subscriptions.isEmpty else {
            showNotice(title: "检查结果", message: "暂无订阅可检查，先导入 OPML 或添加订阅。")
            return
        }
        let pausedCount = appState.subscriptions.filter(\.isPaused).count
        let client = RSSClient()
        var updated = appState.subscriptions
        for index in updated.indices {
            guard !updated[index].isPaused else { continue }
            let (_, status, _) = await client.fetchFeed(updated[index])
            updated[index].feedStatus = status
            updated[index].lastCheckedAt = Date()
        }
        appState.subscriptions = updated
        // Persist the new statuses (and pause flags) so a check survives
        // relaunch; the per-row status badge already shows failures inline.
        Store.updateSubscriptions(updated, in: modelContext)
        let checked = updated.count - pausedCount
        let okCount = updated.filter { $0.feedStatus == .active || $0.feedStatus == .redirected }.count
        let failedCount = updated.filter { $0.feedStatus == .notFound }.count
        let unknownCount = checked - okCount - failedCount
        var summary = "已检查 \(checked) 个订阅：\(okCount) 个正常、\(failedCount) 个失效"
        if unknownCount > 0 { summary += "、\(unknownCount) 个状态未知" }
        if pausedCount > 0 { summary += "（\(pausedCount) 个已暂停，未检查）" }
        summary += "。失效的订阅在列表中有状态徽标。"
        showNotice(title: "检查结果", message: summary)
    }

    private func showNotice(title: String, message: String) {
        noticeTitle = title
        noticeMessage = message
    }
}

// MARK: - Row

// MARK: - Row favicon (no model change)
//
// The favicon is derived, not stored: `https://<host>/favicon.ico`
// from the feed URL's host (falling back to the website URL's host),
// loaded with AsyncImage. A missing favicon (404, offline host, no
// host at all) falls back to the default icon — never a crash, never
// a blank hole. No new field on Subscription (Models.swift belongs
// to another group).
private struct FeedFaviconView: View {
    var subscription: Subscription

    private var faviconURL: URL? {
        guard let host = subscription.feedURL?.host ?? subscription.websiteURL?.host,
              !host.isEmpty else { return nil }
        return URL(string: "https://\(host)/favicon.ico")
    }

    private var defaultIcon: some View {
        Image(systemName: "rss")
            .foregroundStyle(.secondary)
            .frame(width: 28, height: 28)
    }

    var body: some View {
        if let faviconURL {
            AsyncImage(url: faviconURL) { phase in
                switch phase {
                case .success(let image):
                    image
                        .resizable()
                        .scaledToFit()
                        .frame(width: 28, height: 28)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                default:
                    defaultIcon
                }
            }
            .frame(width: 28, height: 28)
        } else {
            defaultIcon
        }
    }
}

private struct SubscriptionRow: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    var subscription: Subscription
    var onDelete: () -> Void

    var body: some View {
        NavigationLink {
            SubscriptionDetailView(subscription: subscription)
        } label: {
            HStack(spacing: 10) {
                FeedFaviconView(subscription: subscription)
                VStack(alignment: .leading, spacing: 4) {
                    Text(subscription.title)
                        .font(.headline)
                        .lineLimit(2)
                    HStack(spacing: 6) {
                        Text(subscription.sourceType.displayName)
                        Text("·")
                        FeedStatusBadge(status: subscription.isPaused ? .paused : subscription.feedStatus)
                        if subscription.unreadCount > 0 {
                            Text("\(subscription.unreadCount) 未读")
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    // No feed URL is shown explicitly, never silently
                    // skipped: a tracker-only subscription (DOI /
                    // keyword, no RSS address) must read as such.
                    if subscription.feedURL == nil {
                        Text("无 RSS 地址")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Text(subscription.updateFrequency.displayName)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    if let lastCheckedAt = subscription.lastCheckedAt {
                        Text("上次检查：\(lastCheckedAt.formatted(date: .abbreviated, time: .shortened))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                Spacer()
            }
        }
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(subscription.isPaused ? "恢复" : "暂停") {
                togglePaused()
            }
            .tint(.primary)
            Button("删除", role: .destructive) {
                onDelete()
            }
        }
        .contextMenu {
            Picker("更新频率", selection: Binding(
                get: { subscription.updateFrequency },
                set: { setFrequency($0) }
            )) {
                ForEach(UpdateFrequency.allCases, id: \.self) { frequency in
                    Text(frequency.displayName).tag(frequency)
                }
            }
        }
    }

    private func togglePaused() {
        guard let index = appState.subscriptions.firstIndex(where: { $0.id == subscription.id }) else { return }
        appState.subscriptions[index].isPaused.toggle()
        if appState.subscriptions[index].isPaused {
            appState.subscriptions[index].feedStatus = .paused
        }
        Store.updateSubscription(appState.subscriptions[index], in: modelContext)
    }

    private func setFrequency(_ frequency: UpdateFrequency) {
        guard let index = appState.subscriptions.firstIndex(where: { $0.id == subscription.id }) else { return }
        appState.subscriptions[index].updateFrequency = frequency
        // NOTE: frequency is intentionally not persisted here —
        // StoredSubscription has no column for it (see Store.swift).
        // It stays in-memory until the model gains one.
    }
}

// MARK: - OPML FileDocument for export

private struct OPMLDocument: FileDocument {
    static var readableContentTypes: [UTType] { [FeedsView.opmlExportContentType] }
    var text: String

    init(text: String) { self.text = text }

    init(configuration: ReadConfiguration) throws {
        guard let data = configuration.file.regularFileContents,
              let text = String(data: data, encoding: .utf8) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        self.text = text
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(text.utf8))
    }
}
