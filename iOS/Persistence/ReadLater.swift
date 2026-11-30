import Foundation
import SwiftData

/// 稍后读队列（2026-11-30，第三档 C 组）。
///
/// 一篇论文只能在队列里出现一次（`paperID` 唯一）；重复加入是
/// 更新来源/时间，不是新增一行。队列走 SwiftData 持久化，重启后
/// 还在；只存本地，不上传、不进后端、不做多设备同步（明确不做：
/// 不碰 iCloud 同步、不做账号体系）。
///
/// 与收藏严格互不干扰：进队列不改任何收藏状态，收藏也不自动进
/// 队列。队列只记录“以后再读”这一件事，不碰
/// `StoredPaper` 的任何字段。
///
/// 来源只有两种：从 Today 加入、从 Library 加入。Reader 工具栏
/// 的按钮不知道自己是从哪路进来的，调用时默认记 `.today`（兜底；
/// 见 ReaderView.toggleReadLater），Today / Library 的行加入时
/// 传真实来源。

enum ReadLaterSource: String, Codable, CaseIterable, Sendable {
    case today
    case library

    var displayName: String {
        switch self {
        case .today: return "Today"
        case .library: return "Library"
        }
    }
}

@Model
final class StoredReadLater {
    @Attribute(.unique) var paperID: String
    var addedAt: Date
    /// `ReadLaterSource` 的 rawValue。存 String 而不是枚举本身：
    /// 将来多一种来源时，旧行读回仍能降级为 `.today` 而不是整行失败。
    var sourceRaw: String

    var source: ReadLaterSource {
        get { ReadLaterSource(rawValue: sourceRaw) ?? .today }
        set { sourceRaw = newValue.rawValue }
    }

    init(paperID: String, source: ReadLaterSource, addedAt: Date = Date()) {
        self.paperID = paperID
        self.addedAt = addedAt
        self.sourceRaw = source.rawValue
    }

    /// 便利初始化器：指定初始化器不能委托（`self.init`），@Model 类也一样，
    /// 所以这一支必须是 `convenience init`，经由上面的指定初始化器赋值。
    /// 调用点不变：`StoredReadLater(paper:source:)` 签名与之前完全相同。
    convenience init(paper: Paper, source: ReadLaterSource, addedAt: Date = Date()) {
        self.init(paperID: paper.id, source: source, addedAt: addedAt)
    }
}

// MARK: - Store 扩展：稍后读队列

extension Store {
    /// 加入稍后读队列。已在队列里时只刷新加入时间与来源，不新增
    /// 行（`paperID` 唯一）。返回 false 仅当保存本身失败。
    /// 注意：只写 `StoredReadLater`，不碰收藏与已读状态。
    @MainActor
    @discardableResult
    static func addToReadLater(_ paper: Paper, source: ReadLaterSource, in context: ModelContext) -> Result<Void, StoreError> {
        let paperID = paper.id
        let descriptor = FetchDescriptor<StoredReadLater>(predicate: #Predicate { $0.paperID == paperID })
        if let row = try? context.fetch(descriptor).first {
            row.addedAt = Date()
            row.source = source
        } else {
            context.insert(StoredReadLater(paper: paper, source: source))
        }
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    /// 移出稍后读队列（左滑删除、或“标为已读”走的也是这一步）。
    /// 返回 false 表示队列里本来就没有这一篇。只删队列行，不删
    /// 论文、不改收藏与已读状态。
    @MainActor
    @discardableResult
    static func removeFromReadLater(paperID: String, in context: ModelContext) -> Result<Void, StoreError> {
        let descriptor = FetchDescriptor<StoredReadLater>(predicate: #Predicate { $0.paperID == paperID })
        guard let row = try? context.fetch(descriptor).first else { return .failure(.notFound("稍后读里的这篇")) }
        context.delete(row)
        do {
            try context.save()
            return .success(())
        } catch {
            return .failure(.saveFailed)
        }
    }

    /// 是否已在稍后读队列里（Reader 工具栏按钮的显示状态就读这个）。
    @MainActor
    static func isInReadLater(paperID: String, in context: ModelContext) -> Bool {
        let descriptor = FetchDescriptor<StoredReadLater>(predicate: #Predicate { $0.paperID == paperID })
        return (try? context.fetch(descriptor).first) != nil
    }

    /// 整个队列，最近加入的在前。ReadLaterView 的 `@Query` 是同一
    /// 排序的实时版；这个方法供不需要监听的场合（计数、恢复）用。
    @MainActor
    static func fetchReadLater(in context: ModelContext) -> [StoredReadLater] {
        let descriptor = FetchDescriptor<StoredReadLater>(sortBy: [SortDescriptor(\.addedAt, order: .reverse)])
        return (try? context.fetch(descriptor)) ?? []
    }

    /// 队列里所有 paperID（加入顺序，最近的在前）。
    @MainActor
    static func fetchReadLaterPaperIDs(in context: ModelContext) -> [String] {
        fetchReadLater(in: context).map(\.paperID)
    }

    /// 队列里有几篇（Today 入口行的数字就读这个）。
    @MainActor
    static func fetchReadLaterCount(in context: ModelContext) -> Int {
        fetchReadLater(in: context).count
    }

    /// “读完，标为已读”：先把这一篇移出队列，再按正常打开的口径
    /// 标已读（`markPaperRead`，同时进阅读历史的口径与
    /// AppState.recordRead 一致）。返回 false 表示队列里本来就
    /// 没有这一篇，此时已读状态也不动。
    @MainActor
    @discardableResult
    static func markReadLaterDone(_ paper: Paper, in context: ModelContext) -> Bool {
        guard case .success = removeFromReadLater(paperID: paper.id, in: context) else { return false }
        _ = markPaperRead(paper, in: context)
        return true
    }
}
