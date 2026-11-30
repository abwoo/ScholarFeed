import SwiftUI
import SwiftData

/// 稍后读队列页面（2026-11-30，第三档 C 组）。
///
/// Library 里的一个独立分区入口（接入点见汇报：LibraryView 加
/// 一个 Section 导航到这里）；Today 里的入口行是下面的
/// `ReadLaterTodayEntryRow`，显示队列里有几篇。
///
/// 行为：
/// - 队列走 SwiftData（`StoredReadLater`），按加入时间倒序；
/// - 点行打开 Reader；左滑移出队列（不删论文）；
/// - 左滑另一侧“标为已读”：移出队列 + 标已读；
/// - 收藏状态这里只做展示（行里的书签标记），不改、不联动：
///   进队列的不自动变收藏，收藏的不自动进队列。
/// - 队列行只有 paperID：论文解析靠 `searchCorpus`（今日 + 收藏
///   里的论文）。一篇论文如果已不在今日列表也不在收藏里（例如
///   订阅被删），行会显示“论文已不在列表中”，仍可左滑删掉，
///   不编一个假标题出来。
struct ReadLaterView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext

    @Query(sort: [SortDescriptor(\StoredReadLater.addedAt, order: .reverse)])
    private var queue: [StoredReadLater]

    var body: some View {
        List {
            if queue.isEmpty {
                ContentUnavailableView {
                    Label("稍后读是空的", systemImage: "clock")
                } description: {
                    Text("在论文页点“稍后读”，或在 Today、Library 里加入，论文会留在这里等你读完。")
                } actions: {
                    Button("去 Today 看看") { appState.selectedTab = .today }
                    Button("去 Feeds 看看") { appState.selectedTab = .feeds }
                }
            } else {
                ForEach(queue) { entry in
                    if let paper = paper(for: entry) {
                        Button { appState.selectedPaper = paper } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                PaperRowView(paper: paper, isSaved: appState.isSaved(paper), isRead: appState.isRead(paper))
                                HStack(spacing: 6) {
                                    Text("加入于 \(SFDateFormatting.dateString(entry.addedAt))")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    Text("· 来自 \(entry.source.displayName)")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                    if ReadingProgress.isFinished(paperID: paper.id) {
                                        Text("· 已读完")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                        .buttonStyle(.plain)
                        .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                        .listRowBackground(Color.clear)
                        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                            Button("移出队列", role: .destructive) {
                                _ = Store.removeFromReadLater(paperID: paper.id, in: modelContext)
                            }
                        }
                        .swipeActions(edge: .leading, allowsFullSwipe: false) {
                            Button("标为已读") {
                                _ = Store.markReadLaterDone(paper, in: modelContext)
                            }
                            .tint(.green)
                        }
                    } else {
                        // 论文已不在今日/收藏列表里：不编标题，只给
                        // paperID 与加入时间，仍可左滑删掉。
                        VStack(alignment: .leading, spacing: 4) {
                            Text("论文已不在列表中")
                                .font(.subheadline)
                            Text("加入于 \(SFDateFormatting.dateString(entry.addedAt)) · 来自 \(entry.source.displayName)")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
                            Button("移出队列", role: .destructive) {
                                _ = Store.removeFromReadLater(paperID: entry.paperID, in: modelContext)
                            }
                        }
                    }
                }
            }
        }
        .navigationTitle("稍后读")
    }

    private func paper(for entry: StoredReadLater) -> Paper? {
        searchCorpus(from: appState).first { $0.id == entry.paperID }
    }
}

/// Today 里的稍后读入口行（接入点见汇报：TodayView 的列表顶部
/// 插入这一行）。显示队列里有几篇，点进去是上面的队列页。
/// 计数是 `@Query` 的实时计数，与 Store 的持久化队列同一来源。
struct ReadLaterTodayEntryRow: View {
    @Query(sort: [SortDescriptor(\StoredReadLater.addedAt, order: .reverse)])
    private var queue: [StoredReadLater]

    var body: some View {
        NavigationLink {
            ReadLaterView()
        } label: {
            HStack {
                Label("稍后读", systemImage: "clock")
                Spacer()
                if queue.count > 0 {
                    Text("\(queue.count) 篇")
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}
