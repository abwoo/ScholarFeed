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
    @State private var importMessage: String?
    @State private var isCheckingHealth = false

    private var filteredSubscriptions: [Subscription] {
        guard let selectedType else { return appState.subscriptions }
        return appState.subscriptions.filter { $0.sourceType == selectedType }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("来源类型") {
                    Picker("来源类型", selection: $selectedType) {
                        Text("全部").tag(SourceType?.none)
                        ForEach(SourceType.allCases, id: \.self) { type in
                            Text(type.displayName).tag(SourceType?.some(type))
                        }
                    }
                    .pickerStyle(.menu)
                }
                ForEach(sortedCollections, id: \.id) { collection in
                    let subs = filteredSubscriptions.filter { $0.collectionID == collection.id }
                    if !subs.isEmpty {
                        Section(collection.name) {
                            ForEach(subs) { subscription in
                                SubscriptionRow(subscription: subscription)
                            }
                            .onMove { source, destination in
                                move(subscriptionIDs: subs.map(\.id), source: source, destination: destination)
                            }
                        }
                    }
                }
                let ungrouped = filteredSubscriptions.filter { $0.collectionID == nil }
                if !ungrouped.isEmpty {
                    Section("未分组") {
                        ForEach(ungrouped) { subscription in
                            SubscriptionRow(subscription: subscription)
                        }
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
                        Label("检测失效", systemImage: "checkmark.shield")
                    }
                    .disabled(isCheckingHealth)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    EditButton()
                }
            }
            .fileImporter(isPresented: $isImporting, allowedContentTypes: [UTType(filenameExtension: "opml") ?? .xml, .xml]) { result in
                importOPML(result: result)
            }
            .fileExporter(isPresented: $isExporting, document: OPMLDocument(text: OPMLParser.export(collections: appState.collections, subscriptions: appState.subscriptions)), contentType: UTType(filenameExtension: "opml") ?? .xml, defaultFilename: "ScholarFeed.opml") { _ in }
            .alert("导入结果", isPresented: Binding(get: { importMessage != nil }, set: { if !$0 { importMessage = nil } })) {
                Button("好", role: .cancel) { importMessage = nil }
            } message: {
                Text(importMessage ?? "")
            }
        }
    }

    private var sortedCollections: [Collection] {
        appState.collections.sorted { $0.sortOrder < $1.sortOrder }
    }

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
    }

    private func importOPML(result: Result<URL, Error>) {
        switch result {
        case .failure(let error):
            importMessage = "导入失败：\(error.localizedDescription)"
        case .success(let url):
            do {
                let data = try Data(contentsOf: url)
                let feeds = try OPMLParser.parse(data)
                let (collections, subscriptions) = OPMLParser.subscriptions(from: feeds)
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
                importMessage = "已导入 \(newSubscriptions.count) 个订阅，\(newCollections.count) 个分组。"
            } catch {
                importMessage = "导入失败：\(error.localizedDescription)"
            }
        }
    }

    private func checkHealth() async {
        isCheckingHealth = true
        defer { isCheckingHealth = false }
        let client = RSSClient()
        var updated = appState.subscriptions
        for index in updated.indices {
            guard !updated[index].isPaused else { continue }
            let (_, status) = await client.fetchFeed(updated[index])
            updated[index].feedStatus = status
            updated[index].lastCheckedAt = Date()
        }
        appState.subscriptions = updated
    }
}

// MARK: - Row

private struct SubscriptionRow: View {
    @Environment(AppState.self) private var appState
    var subscription: Subscription

    var body: some View {
        HStack(spacing: 10) {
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
                Text(subscription.updateFrequency.displayName)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(subscription.isPaused ? "恢复" : "暂停") {
                togglePaused()
            }
            .tint(.primary)
            Button("删除", role: .destructive) {
                appState.subscriptions.removeAll { $0.id == subscription.id }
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
    }

    private func setFrequency(_ frequency: UpdateFrequency) {
        guard let index = appState.subscriptions.firstIndex(where: { $0.id == subscription.id }) else { return }
        appState.subscriptions[index].updateFrequency = frequency
    }
}

// MARK: - OPML FileDocument for export

private struct OPMLDocument: FileDocument {
    static var readableContentTypes: [UTType] { [UTType(filenameExtension: "opml") ?? .xml] }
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
