# 稍后读队列与阅读进度（第三档，2026-11-30；多设备同步不做）

## 稍后读队列

- 模型：`StoredReadLater`（`iOS/Persistence/ReadLater.swift`），`paperID` 唯一、`addedAt`、来源 `today` / `library`；已注册进 `ScholarFeedApp` 的 Schema（轻量迁移加表，无旧行要迁）。
- Store 方法（扩展放新文件里，`Store.swift` 未动）：`addToReadLater`（已在队列时只刷新时间与来源，不建重复行）、`removeFromReadLater`、`isInReadLater`、`fetchReadLater` / `fetchReadLaterPaperIDs` / `fetchReadLaterCount`、`markReadLaterDone`（移出队列 + 按正常口径标已读）。
- 与收藏互不干扰：队列代码不调用 `setPaperSaved` / `toggleSaved`，不读写 `isSaved`（静态测试断言）；Reader 里收藏与“稍后读”是两个独立工具栏按钮。
- 入口：Reader 工具栏“稍后读”按钮；Library “稍后读”分区页（`ReadLaterView`，按加入时间倒序，点行开 Reader，左滑删除是“移出队列”，另一侧左滑“标为已读”）；Today 顶部入口行（`ReadLaterTodayEntryRow`，`@Query` 实时计数，显示“X 篇”）。
- 队列行只存 paperID：论文若已不在今日/收藏列表里，显示“论文已不在列表中”而不编假标题，仍可左滑删掉。
- 只存本地，不上传、不进后端，不碰 iCloud 同步、不做账号体系。

## 阅读进度与预计时间

- 预计时间（`ReadingTimeEstimate`，`iOS/Features/Reader/ReadingProgress.swift`）：中文约 400 字/分钟、英文约 200 词/分钟，向上取整、至少 1 分钟；空文本返回 nil、不编数字；UI 文案永远是“约 X 分钟（估算）”。
- 进度（`ReadingProgress`）：UserDefaults 按 paperID 存 0–1 进度 + 最后阅读时间，只存本地；进度 ≥ 0.95 标已读。
- 恢复：`ScrollViewReader` + 5 个离散锚点（顶部 / 1/4 / 1/2 / 3/4 / 底部），Reader 在各锚点 `.onAppear` 时记录里程碑，打开时滚回上次进度对应的最近锚点；顶部 `ReadingProgressHeaderView` 显示预计时间 + 进度条 + 已读百分比，≥0.95 显示“已读完”。预计文本取摘要 + 已缓存全文。
- 局限：进度恢复是“附近”，不是精确到行；一次阅读会话内只增不减（往回滚不写回去）；全文还没加载出来时只按摘要估算，数字偏小是已知边界，文案已写明是“估算”。

## 多设备同步（用户明确不做）

- 不做 iCloud 同步、不做账号体系；稍后读队列与阅读进度只存本机。换设备需重新加入队列、进度不带过去。
