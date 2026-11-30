# 订阅同步（Subscription Sync）

> 2026-11-30，C 组。iOS 订阅库与后端订阅库的实时（拉取时）双向同步。
> 状态：后端已实现并测试通过（`Backend/tests/test_sync.py`，12 个）；
> iOS 只做静态检查，本机无 Xcode，需用户在 Mac 上编译 + 真机复核。

## 1. 同步方向：双向，无主端

没有哪一端是“准”的。iOS 与后端各自持有订阅库，同步时双向合并：

- iOS 启动时（`AppState.restorePersistedState` 内后台触发）与每次刷新时
  （`AppState.refreshToday` 开头，先同步再拉文章）各跑一轮。
- 每轮两步：先推本地变更（push），再拉后端变更（pull）。
- 未配置后端（`backendBaseURL` 为空）时不跑同步，App 只走本地 RSS，
  与以前的行为完全一致。

## 2. 键：订阅 UUID

- 同步键是订阅的 UUID。iOS 侧就是 `Subscription.id`；后端把它原样存在
  `Subscription.client_uuid` 列里，推上来的变更先按 `client_uuid` 找行。
- 后端先有、iOS 后有的订阅（OPML 导入、旧版 `POST /` 建的）没有
  `client_uuid`，按后端稳定的 uuid5 id（`subscription_uuid`，即 API 返回
  的 `id`）找行；iOS 拉下来后就以这个 id 为本地 id，此后按它同步。
- 同一个订阅在两端用不同 UUID 各建了一份时，同步不会按 feed URL 合并
  它们（v1 不做 URL 去重），会并存两条。这是已知局限，见 §7。

## 3. 冲突规则：最新者胜（last-writer-wins，按 `updated_at`）

- 每条订阅带一个最后写入时间戳 `updated_at`。
  - 后端：`Subscription.updated_at`（`TimestampMixin`，写库时更新）；
    同步写入时以变更自带的时间戳为准，不用服务器接收时间。
  - iOS：`StoredSubscription.updatedAt`，只在用户有意义的改动时 bump
    ——改名、改订阅地址、改网站、改分类、暂停/恢复、改更新频率。
    刷新时的记账字段（`unreadCount` / `lastCheckedAt` / `lastError` /
    `feedStatus`）不 bump，否则一次常规拉取会谎称“最新”而压掉另一台
    设备上的真实改名。
- 比较规则：`本地 updated_at >= 远端 updated_at` 时本地胜，否则远端胜。
  时间戳相等时推的一侧胜出（服务端按 `本地 >= 远端` 接受；拉取时
  相等也以远端内容覆盖，但推成功后两端内容本就一致，那次覆盖是
  无操作，不会把本地改动翻回去）。
- 输的一方不丢提示：推上去被拒的变更进响应里的 `rejected`
  （`reason: "remote_newer"`），胜方的远端版本同时在 `changes` 里返回，
  iOS 当场用胜方覆盖本地行。被拒的胜方版本**无视 `since` 水印也返回**
  ——否则客户端水印已超前时会永远收不到胜方版本，本地一直拿着输掉的
  旧值、每次推都被拒。
- 未读数、上次检查时间、最后错误是本地运营状态，不参与同步、不被
  远端覆盖。

## 4. 删除：tombstone（`deleted_at` / `is_deleted`）

- 删除不是真删行。两端都一样：
  - iOS：`Store.deleteSubscription` 只写 tombstone——行保留，
    `deletedAt` / `updatedAt` 置为现在；`fetchSubscriptions` 当即隐藏它，
    界面上的表现与真删无异。tombstone 只有在同步推上去并被服务端
    `applied` 确认后，才由 `purgeSyncedTombstones` 真正清除。
  - 后端：`DELETE /subscriptions/{id}` 与同步里的删除变更都是软删除——
    行保留（`deleted_at` 置位、`enabled` 置 false，调度不再轮询它），
    所属来源行删除；`GET /subscriptions/`、`GET /feeds/`、
    `GET /subscriptions/unread-counts` 一律不再列出它；再删一次返回 404。
    之前要求“删后 `SubscriptionSource` 计数为 0”的测试仍通过。
- 远端 tombstone 拉下来时，iOS 只有在本地行不比它新时才删本地行；
  本地有更新的编辑时保留本地行，下一次推会把它复活。
- 复活：对 tombstone 的一次更新、且 `updated_at` 比 tombstone 新时，
  tombstone 清除、订阅恢复（订阅地址随变更一起带回来时重建来源行）。
- 删一个服务端从未见过的 id：返回 `applied`（确认收到、无事可做），
  不报错，客户端可以安心清除自己的 tombstone。
- 删后重导同一份 OPML：`upsertSubscriptions` 遇到 tombstone 行会清掉
  tombstone（复活），而不是静默保持删除。

## 5. 离线行为：本地为准，失败不丢数据

- 离线（无网、后端不可达、HTTP 非 2xx）时，推或拉抛错，**什么都不改**：
  本地行（含 tombstone）原样保留，水印不前进，下一次同步原样重试。
  同步失败绝不删本地数据。
- 同步失败有明确提示：`AppState.subscriptionSyncError` 记一条中文原因
  （“订阅同步失败（…）：本地订阅未丢失，下次联网时重试。”）；
  `refreshToday` 在论文刷新本身无其他原因可报时，把它写进
  `lastRefreshError`，由 Today 顶部的失败横幅显示出来。
- 同步失败不阻塞论文刷新：`refreshToday` 先同步、再拉文章，同步抛错
  只记错误，照常走本地 RSS / 后端日报拉取。
- 单条坏变更不毁整批：同步请求里某条变更非法（空名、未知
  `updateFrequency`）只拒那一条进 `rejected`，其余照常应用。
  坏时间戳按 epoch 计（永远输给真实写入），不抛错。
- 水印是**服务端时钟**：拉取成功后把响应里的 `server_time` 存为
  `lastSyncedAt`（UserDefaults），不用设备时钟，避免设备时钟 skew
  让后面的拉取漏掉远端行。水印只在 pull 成功后前进；push 成功、
  pull 失败时水印不动，下次重拉是幂等的（按 `updated_at` 比较，
  同一份远端变更应用两次结果不变）。

## 6. 接口

### `POST /subscriptions/sync`（bare 与 `/api/v1` 均挂载）

请求：

```json
{
  "changes": [
    {
      "id": "客户端 UUID",
      "title": "Feed A",
      "feedURL": "https://a.example/feed.xml",
      "websiteURL": "https://a.example/",
      "updateFrequency": "daily",
      "enabled": true,
      "category": "分组名",
      "updated_at": "2026-11-30T12:00:00Z",
      "deleted_at": null,
      "is_deleted": false
    }
  ],
  "since": "2026-11-01T00:00:00Z"
}
```

- `changes` 里的字段除 `id` 外全可选：只带改了的字段；删除只带
  `is_deleted: true` + `deleted_at`。`since` 为 null 表示首次同步。
- `updateFrequency` 用后端小写 slug（`hourly` / `daily` /
  `alternate_days` / `weekly` / `manual`），不是 iOS 的显示串。

响应：

```json
{
  "applied": ["客户端 UUID"],
  "rejected": [{"id": "客户端 UUID", "reason": "remote_newer"}],
  "changes": ["自 since 起有变的远端订阅（含 tombstone），胜方版本必在其中"],
  "id_map": {"客户端 UUID": "服务端稳定 uuid5 id"},
  "server_time": "2026-11-30T12:00:00Z"
}
```

`changes` 里的每条是 `GET /subscriptions/` 的同一形状，另带
`updated_at` / `deleted_at` / `is_deleted` / `client_uuid`。

### iOS 调用方

- `APIClient.syncSubscriptions(changes:since:)`（`POST`，与 `get` 同款
  auth / 状态码 / ISO-8601 编解码）。
- `Store.pushLocalChanges(baseURLString:in:)` /
  `Store.pullRemoteChanges(baseURLString:in:)` /
  `Store.syncSubscriptions(baseURLString:in:)`（push + pull 一轮，
  返回 `SubscriptionSyncReport{pushed, pulled, rejected}`）。
- `Store.fetchDirtySubscriptionChanges(since:in:)`（水印之后有变的
  本地行，tombstone 在内）、`Store.applyRemoteSubscriptionChanges`
  （按行比 `updatedAt` 的 LWW 应用）、`Store.purgeSyncedTombstones`。

## 7. 已知局限（未做）

- 同一 feed 在两端各建一份时不按 URL 合并，会并存（见 §2）。要修需
  在服务端以规范化 URL 为第二键做去重合并，有误删风险，v1 不做。
- 分类只按名同步：远端 `category` 是分组名，iOS 按名找本地分组 id，
  找不到时订阅落到未分组，不自动建组。分组本身（新建/重命名/删除）
  不同步，只同步订阅行上的分组归属。
- 排序（`sortOrder`）是本地展示顺序，不同步。
- 阅读状态（已读/收藏）不同步，只同步订阅本身。
- iOS 后台刷新（BGTask）未加：同步只在启动与刷新时跑，不在后台跑。
- 冲突无 UI：输的一方静默被胜方覆盖（已在数据层保证一致），没有
  “保留两者 / 手动选”的冲突解决界面。
- 无后端时 tombstone 行一直留在本地库（只有服务端确认后才清除），
  占一行数据，无功能影响。

## 8. 已读视觉与返回滚动位置（同轮 C 组，见代码）

- 已读行变灰：`PaperRowView`（`iOS/DesignSystem/Components.swift`）
  新增 `isRead` 参数，已读行整体 `opacity 0.55`、标题字重由默认降为
  `.light`，未读保持原样；数据模型未动，调用方传
  `AppState.isRead(paper)`（与未读计数同一套已读集合）。
  Today、订阅详情、搜索、Library 的全部 9 处调用点都已传参。
- 返回滚动位置：`TodayView` 与 `SubscriptionDetailView` 用
  `ScrollViewReader` + 行 `.id(paper.id)`，点开文章前记
  `lastOpenedPaperID`，Reader 关闭（`selectedPaper` 变 nil）时
  `scrollTo(id, anchor: .top)` 回到那篇文章；行已不在列表里时
  `scrollTo` 无操作，不崩。
