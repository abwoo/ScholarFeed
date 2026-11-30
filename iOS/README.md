# ScholarFeed — iOS

Academic Feed Reader：Reeder 的阅读体验 + Feedly 的订阅能力 + Google Scholar 的学术追踪。不是简单 RSS 阅读器，也不是 Zotero。

通用产品：出厂完全空白——无示例论文、无预设分类、无预设检索；用户自行添加订阅、导入自己的 OPML 文件、创建自己的分类与检索。EEG/BCI 只是验证用的测试集（见顶层 README §验证路线），不是产品默认值。

## 打开与运行（Mac + Xcode 26）

最低要求：macOS（Xcode 26）、iOS 26.0+ 真机或模拟器、XcodeGen。

```bash
cd ~/workspace/scholarfeed/iOS
brew install xcodegen        # 只需一次
xcodegen generate            # 生成 ScholarFeed.xcodeproj
open ScholarFeed.xcodeproj   # 在 Xcode 26 中打开
```

然后选 `ScholarFeed` scheme、iOS 26 模拟器（或真机），按 ⌘R 运行。首次运行为空状态：Today / Feeds / Search / Library 四个 Tab 均为空并指引导入 OPML 或添加订阅；导入或添加后显示真实内容。用户已在 Mac 上编译通过（2026-11-30），编译无 bug；本仓库同时收录用户生成的 `ScholarFeed.xcodeproj`（project.pbxproj 与共享 scheme），`xcodegen generate` 仍可重新生成。

单元测试：⌘U，或 `xcodebuild test -scheme ScholarFeed -destination 'platform=iOS Simulator,name=iPhone 17'`。

## 依赖

**无第三方依赖。** 只用 Apple 框架：SwiftUI、SwiftData、PDFKit、WidgetKit、Translation、Security（Keychain）。不引入 GRDB、不引入任何 Pod / SPM 包。

## 持久化：二选一已定 — SwiftData

只用 **SwiftData**（`Persistence/Store.swift` 中的 `StoredPaper` / `StoredSubscription` / `StoredHighlight`）。GRDB / SQLite + FTS5 曾被考虑，未采用：数据模型小（论文、订阅、高亮）、未来可选 iCloud 同步、不引入第三方依赖。全文检索目前走内存内的 `Core/SearchEngine.swift`（日报级语料，非全网索引）；图书馆超过约 5 万篇时再评估 FTS5，**不**提前加第二套存储。

密钥（后端 Token、Zotero Key 等）只存 Keychain（`Persistence/KeychainHelper.swift`），不进 UserDefaults、代码或 SwiftData。

## 结构

```
iOS/
├── project.yml                  # XcodeGen 工程定义（唯一工程入口）
├── README.md                    # 本文件
├── Resources/Info.plist
├── App/
│   ├── ScholarFeedApp.swift     # @main 入口，注入 AppState + SwiftData 容器
│   ├── AppState.swift           # 会话状态（@Observable）：Tab、选中论文、设置、刷新
│   └── ContentView.swift        # 四 Tab：Today / Feeds / Search / Library
├── Core/
│   ├── Models.swift             # Paper 等领域模型，与后端字段一一对齐
│   ├── Deduplication.swift      # 去重：DOI > arXiv ID > PMID > 归一化标题
│   ├── OPMLParser.swift         # OPML 2.0 解析/导出（用户自己的 OPML 文件）
│   ├── SearchEngine.swift       # 本地全文检索（标题 > 作者/期刊 > 关键词 > 摘要）
│   └── SampleData.swift         # 出厂空白：各数组均为空，无示例数据（仅保留骨架供引用不断）
├── DesignSystem/
│   ├── Colors.swift             # 黑白灰 + 系统色，无彩色强调
│   ├── Glass.swift              # Liquid Glass 封装 + AI 摘要依据标签
│   └── Components.swift         # PaperRow、关键词 chips、订阅状态徽标
├── Networking/
│   ├── APIClient.swift          # 后端 /api/v1（base URL 在设置里填，不硬编码）
│   └── RSSClient.swift          # 本地直拉 RSS 2.0 / Atom / JSON Feed
├── Persistence/
│   ├── Store.swift              # SwiftData 实体 + upsert（见上，二选一已定）
│   └── KeychainHelper.swift     # SecItem 封装
├── Features/
│   ├── Today/TodayView.swift        # 日报（篇数由实际拉到数决定，无上下限），前 3 篇值得精读置顶；无数据时空状态
│   ├── Feeds/FeedsView.swift        # 分类自建/重命名/删除、按类型筛选、OPML 导入导出、检查订阅源、拖动排序、删除、暂停、更新频率
│   ├── Search/SearchView.swift      # 本地检索 + 后端检索 + 已保存的检索（用户自建/自删，无预设）
│   ├── Library/LibraryView.swift    # 收藏 / 离线 PDF / 标签 / 阅读历史（四项均可点进详情列表，再点进 Reader）
│   ├── Reader/ReaderView.swift      # 摘要、PDFKit、高亮批注、离线下载、翻译、BibTeX/RIS、Zotero、原文跳转、AI 摘要
│   ├── Settings/SettingsView.swift  # 后端地址、Token、AI 筛选开关（日报上下限已删）
│   └── AddFeed/AddFeedView.swift    # 智能识别入口（URL/DOI/期刊名/关键词）
├── Extensions/ShareExtension/       # 分享扩展：只接 URL/DOI 文本，经 App Group 交给主 App
├── Widgets/TodayWidget.swift        # WidgetKit 今日日报小组件
└── Tests/ScholarFeedTests.swift     # OPML 解析、去重、检索、OPML 导出回环
```

## 后端对接

`Networking/APIClient.swift` 按任务指定的 `/api/v1` 契约写：

- `GET /api/v1/digests/today` → `DailyDigest`（最新日报；无日报时 404）
- `GET /api/v1/papers` / `GET /api/v1/papers/{id}` → `Paper`（`{id}` 可为 DOI 或数据库 id）
- `GET /api/v1/subscriptions` → iOS 形状（UUID id + `feedURL`，B 组 2026-11-30 已对齐），`POST /api/v1/subscriptions`
- `GET /api/v1/search?q=…` → 信封 `{query, mode, fts_query, results}`（A 组 2026-11-30 已接库，`mode=semantic` 明确报不可用）

`Paper` 的字段与任务给定的后端核心模型字段同名：`id, title, authors, doi, pmid, arxivId, journal, publishedAt, abstract, keywords, source, sourceType, openAccess, pdfUrl, versions`。Base URL 为空时应用工作在**本地 RSS 模式**，不报错、不编造数据。

**✅ 对接差异已对齐（2026-11-30 联调 D）**：后端现把路由同时挂在裸路径（`/papers`、`/subscriptions`、`/feeds`、`/search`、`/digests`）和 `/api/v1` 前缀下；`Paper.id` 序列化为字符串（有 DOI 用 DOI，否则数据库 id 转字符串），整数主键保留在 `db_id`，snake_case 与 camelCase 键双发；`GET /api/v1/digests/today` 与 `GET /api/v1/digests/{id}` 在 `body_markdown` 之外还返回结构化 `papers` 列表与 `deep_dive_paper_ids`；`APIClient.fetchToday()` 已改走该端点并把后端整数 digest id 确定性映射为 UUID。B 组已对齐：`GET /api/v1/subscriptions` 返回 iOS 形状（UUID id + `feedURL`）、`GET /api/v1/papers/{id}` 查不到返回 HTTP 404、`GET /api/v1/papers/{id}/summary` 抽取式摘要端点已通；A 组已对齐：`GET /api/v1/search` 已接库。详见顶层 `Documentation/api.md`。

## 空白交付与诚实规则（2026-11-30 用户真机反馈后）

- 出厂完全空白：首次启动无任何论文、订阅、分类、检索；Today / Feeds / Search / Library 均为空状态并指引导入 OPML 或添加订阅。**不显示任何示例论文**，示例横幅已删除。
- 不爬 Google Scholar 网页，不绕过付费墙：付费论文只给机构权限 / OA 入口。
- AI 筛选默认关闭，可关闭，不悄悄删订阅论文；开启也只影响排序与标注。
- AI 摘要只标注「基于摘要」：摘要端点是抽取式、只复用摘要原句，不读全文、不调外部模型；后端未接入或论文无摘要时显示“摘要暂不可用”，不编造内容。
- Google Scholar / Scopus 提醒：应用不伪装已订阅，只给配置向导与官方入口（scholar.google.com、scopus.com），需用户在官方页面登录开启邮件提醒；不代登、不存第三方账号密码。
- 日报篇数由实际拉到的论文数决定，不设上下限；分类、检索、标签全部由用户自建、自删。

## 验证状态（截至 2026-11-30）

- **用户已在 Mac 上编译通过（2026-11-30）**：用户下载 GitHub 版本、解压后在自己电脑上跑通并装到手机，编译无 bug；其 9 处 Xcode 修复（SwiftData import、Translation 新写法、日期格式、`nonisolated`、Sendable、Info.plist、Widget plist）已原样合并进本仓库，另有 `ScholarFeed.xcodeproj`（project.pbxproj 与共享 scheme）一并入库。
- **本机（Linux）未编译验证**：本机无 `swiftc` / `xcodebuild`，只做静态检查（括号平衡、引用存在性）。2026-11-30 真机反馈轮的改动（空白交付、分类自建/删除、OPML 导入修通、已保存检索、Library 详情页）同样只做了静态检查，需用户在 Mac 上重新编译 + 真机复核。
- **真机反馈第二轮（2026-11-30，只做静态检查，未编译）**：新建分类提示词删示例、分类折叠/展开（@AppStorage Data + JSON 存 `Set<UUID>`）、订阅详情页新建（`SubscriptionDetailView.swift`，已进 `project.pbxproj`）并打通拉取全链路、Today 出现时自动刷新 + 后端失败回退本地 RSS + `lastRefreshError` 中文原因、保存检索后清空搜索框；`RSSClient.fetchFeed` 签名改为 `(papers:status:error:)`；用户 4 处 Xcode 修复（`SampleData` static let、`AddFeedView` import SwiftData、`FeedsView` opmlExportContentType 加 nonisolated、`SearchView` savedSearches 改 @AppStorage Data + JSON）已原样合并，未覆盖。需用户在 Mac 上重新编译 + 真机复核。
- 真机复核清单：空状态 → 导入自己的 OPML 文件 → 新建分类、删订阅 → 点“值得精读”进 Reader → Library 四项点进详情 → 搜索里保存/删除检索。第二轮追加：新建分类提示词无示例 → 点分类行头部折叠/展开、重启后保持 → 点任一订阅进详情页看文章、点文章进 Reader、刷新按钮 → 订阅后回 Today 应自动出文章、失败时空状态显示中文原因 → 搜索里保存一个检索，保存后列表立即可见。

## 遗留问题

1. **真机反馈轮改动待用户在 Mac 上复核**（2026-11-30）：空白交付、分类自建/删除、OPML 导入修通、已保存检索、Library 详情页、AddFeed 落盘，均只做静态检查，未在本机编译。
2. **AppIcon 已补（收尾轮 2026-11-30）**：`Resources/Assets.xcassets`，18 张全尺寸，深墨蓝底 + 白色书签。
3. **AI 摘要已接后端（B 组 2026-11-30，未编译验证）**：Reader 调 `GET /api/v1/papers/{id}/summary`，只复用摘要原句的抽取式摘要，不调 LLM；无摘要时显示“摘要暂不可用”。旧的“基于全文”依据选择器已删（端点只支持基于摘要，提供该选项会撒谎）。
4. **Widget 已接真实共享数据（收尾轮 2026-11-30）**：主 App 每次刷新后把日报写入 App Group 共享存储，无数据显“暂无今日日报”。
5. **分享扩展交接已闭环（B 组 2026-11-30，未编译验证）**：扩展把 URL 写入 App Group 的 `pendingSharedURL`，主 App 启动时 `consumePendingSharedURL()` 读取并路由到 AddFeed 识别。
6. **OPML 导入已持久化（B 组 + 真机反馈轮 2026-11-30，未编译验证）**：导入后调 `Store.upsertSubscriptions` / `upsertCollections` 写 SwiftData，分组持久化（`StoredCollection`）；导入失败根因已修（security-scoped 访问权 + `.opml` 内容类型）。
7. **后端部分就绪（2026-11-30 联调 D）**：`/api/v1` 前缀、Paper 字符串 id、digest 结构化论文列表、subscriptions UUID 形状、search 接库、404、摘要端点均已对齐；`refreshToday()` 现拉取真实订阅数据（本地 RSS 直拉或后端 `fetchToday()`），待在 Mac 上首次联调确认（详见 README「后端对接」一节与顶层 `Documentation/api.md`）。
8. Bundle ID 暂用 `com.abwoo.scholarfeed`；如需改，在 `project.yml` 的 `bundleIdPrefix` 一处改。
9. 已知未做（范围外）：订阅的更新频率（`updateFrequency`）仍只改内存——`StoredSubscription` 无此列，持久化需改数据模型做迁移；`StoredSubscription` 同样无 `websiteURL` / `unreadCount` / `lastCheckedAt` 列。
