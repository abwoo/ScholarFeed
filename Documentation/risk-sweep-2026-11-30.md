# 风险收尾（2026-11-30，编译前最后一轮）

> 目标：用户下一步就要在 Mac + Xcode 26 上编译，本轮把编译前能补的风险一次性补清。
> 本机无 Xcode，所有 iOS 改动只做静态检查（括号平衡、引用核对），未编译；
> 真机/模拟器首编仍需用户在 Mac 上验证。

## 1. 编译风险（已修）

| # | 风险 | 位置 | 修法 |
|---|---|---|---|
| 1 | `Coordinator` 标 `@MainActor`，去 conform 非隔离 ObjC 协议 `UITextViewDelegate` / `UIGestureRecognizerDelegate`，又做 `@objc` selector target，Swift 6 complete 下是隔离错误高危点 | `iOS/Features/Reader/HighlightTextView.swift` | 摘掉 `@MainActor`，改回普通 `NSObject` 子类；UIKit delegate/手势回调本来就在主线程 |
| 2 | `buildMenu` 无条件 `insertSibling(action, afterMenu: .standardEdit)`，若 builder 里没有 `.standardEdit`，插入静默失败，长按选中后看不到“高亮” | `HighlightTextView.swift` | 先查 `builder.menu(for: .standardEdit)`，有则插 sibling，没有则 `insertChild(action, atEndOfMenu: .root)` |
| 3 | `PluginRegistry.refreshFromBackend` / `pushToBackend` 是非隔离 async 方法，接收者是 non-Sendable 的 `@Observable` 类，6 处调用全在主线程 View 里 | `iOS/Core/PluginRegistry.swift` | 两个方法加 `@MainActor` |
| 4 | `AIClient.interpretOnDevice` 在非隔离 async 函数里直调 Foundation Models，Xcode 26 SDK 里是否 `@MainActor` 隔离无法在本机核实 | `iOS/Core/AIClient.swift` | 可用性检查 + 建会话 + `respond` 全包进 `MainActor.run` |
| 5 | `Store.applyPaperFlags` / `applyRemoteFields` 直接改 `@Model` 行，却没标隔离 | `iOS/Persistence/Store.swift` | 两个函数加 `@MainActor` |
| 6 | `ShareViewController.storePendingURL` / `finish` 碰 UIKit 却没标隔离 | `iOS/Extensions/ShareExtension/ShareViewController.swift` | 两个方法加 `@MainActor`，`Task` 改显式 `Task { @MainActor [weak self] in }` |
| 7 | 翻译关掉一次后无法再触发：`triggerTranslation()` 关闭分支只 `invalidate()`，不置 nil，下次点按的是已失效的配置 | `iOS/Features/Reader/ReaderView.swift` | 关闭分支加 `translationConfig = nil`，下次点按重建新 `Configuration` |
| 8 | `SubscriptionDetailView` 里 `if let context = modelContext` 在 Swift 6 下是警告（`ModelContext` 非可选） | `iOS/Features/Feeds/SubscriptionDetailView.swift` | 改成直接传 `modelContext` |

核对通过、无需改：`APIClient.isConfigured` 的 `nonisolated`（读 actor 的 `let`，SE-0306 允许）、`KeychainHelper: Sendable`（无可变状态）、`FeedsView` 的 `nonisolated static let opmlExportContentType`（`UTType` 是 Sendable）、`@preconcurrency import Translation` + `.translationTask`（部署目标 iOS 26 之下）、BGTask 注册写法、新 API 与部署目标一致（全部 ≤ iOS 26，无需 `#available`）。

## 2. 工程文件漂移（已修）

- 磁盘 43 个 Swift 文件全在 pbxproj 的某个 Sources 相里；App 38 个（另 3 个 Tests、1 个 Widget、1 个 Share 扩展文件分属各自 target）；Widgets 与 Share 各 10 个（补了漏掉的 `AppearanceOptions.swift` 与 `StoreBackup.swift`，复用已有 PBXBuildFile ID）。
- `project.yml` 与 pbxproj 对齐：`Plugins.json` 在 Widgets/Share/Tests 的 excludes 里各加一行（否则下次 `xcodegen generate` 会把它塞进扩展与测试包）；App 的 `scheme:` 从错误的 `test:` 改成 `testTargets: [ScholarFeedTests]` + `gatherCoverageData: true`；4 个 target 各补 `DEVELOPMENT_TEAM: 86D6K7A2LH`；App 补 `CODE_SIGN_IDENTITY: "iPhone Developer"`。
- pbxproj 删 Tests 的两行 `BUNDLE_LOADER = "$(TEST_HOST)";`（`TEST_HOST` 未设置，是模板残留）。
- xcscheme：TestAction 加 `codeCoverageEnabled="YES"`，补 ScholarFeedTests 的 BuildActionEntry 与 TestableReference。
- `project.yml` 的 `xcodeVersion: "26.0"` 只是 LastUpgradeCheck 的戳，generate 不拿它校验本机 Xcode 版本，不用改（用户机器是 Xcode 27.2）。

## 3. 配置风险（已修）

- **最严重：全仓库没有任何 `.entitlements` 文件**，代码三处共用 `group.com.abwoo.scholarfeed`，但 capability 从未开启，真机上 `UserDefaults(suiteName:)` 返回 nil，分享扩展交接 + Widget 日报都会静默失效。新建三个 `.entitlements` 文件（主 App / Widget / Share 扩展，同串 group），`project.yml` 各 target 加 `CODE_SIGN_ENTITLEMENTS`，pbxproj 6 个配置已写入。App Groups 能力还需在开发者账号的 App ID 上开通，Automatic 签名一般在首次构建时自动处理。
- `CFBundleDevelopmentRegion = $(DEVELOPMENT_LANGUAGE)` 但 `DEVELOPMENT_LANGUAGE` 没定义：project.yml 与 pbxproj 项目级都钉死 `en`；Widget/Share 的 plist 补 `$(DEVELOPMENT_LANGUAGE)`。
- `LSApplicationQueriesSchemes` 加 `obsidian`；Obsidian 测试按钮先 `canOpenURL` 预检，未装显示中文原因，不再静默无反应。
- BGTask id 与后台模式写进 `project.yml` 的 `info.properties`，防止 `xcodegen generate` 丢掉。

## 4. 迁移与数据风险（已修）

- 迁移备份：`backupStoreFiles` 改返回 `Bool`，逐文件校验拷贝字节数、不一致删残缺目录返回 false；只留最近 5 份（`pruneStoreBackups`）；备份失败时若迁移也失败，告警追加“注意：本次启动未能创建备份”。启动仍不被备份阻塞；迁移失败本身不删库。
- 同步水位推进漏洞：`applyRemoteSubscriptionChanges` 用 `try? save()` 吞错，`pullRemoteChanges` 随后仍推进水位，保存失败时远端变更永久丢失。新增 `StoreSyncError.localSaveFailed`，保存失败即 throw，不推进水位、不清墓碑，下次同步重试。
- 同步平局规则两侧注释钉死：平局新来者胜、最后推送者胜；明确禁止单侧改平局规则。
- 去重池上限：`DEDUP_SCAN_POOL` 上限 20000（`MAX_DEDUP_SCAN_POOL`），非法/≤0 回落 2000；DOI 精确去重是无界兜底。
- `seed --write` 三连炸：先调 `init_db()`、同名订阅跳过、DB 不可用时一句话 + 退出码 1。
- Celery beat 时间漂移：`digest_time`/`digest_timezone` 从 settings 解析（`ZoneInfo` 校验），非法回落 08:30 Asia/Shanghai。
- `.env` 找不到：`config.py` 按文件定位找 `Infrastructure/.env`，本地任意 CWD 启动都找得到。
- `create_all` 竞态、`DATABASE_URL` 写错、compose 四服务无 `restart:`：全部修掉（复核通过即成功、明确报错、`restart: unless-stopped`）。
- 空白 Key 假装已连接：后端 `set_key` strip 后空白抛错、路由映射 400；`has_key` 改判非空值；iOS 保存时 trim。
- RSS 单源无超时：每源 30 秒；http 被 ATS 拦截映射中文原因。后端/AI 调用同样加 30 秒超时。

## 5. 未修、需用户定或真机验证

- 首同步 clobber 隐患：旧行 `updatedAt` 默认 `Date()`，轻量迁移会把旧行填成迁移时刻，首同步全部当脏数据推送。真修需手动迁移（VersionedSchema，旧行置 `distantPast`），超出轻量迁移范围，已在注释写明成因与修法。
- `fetchDirty` 用 `updatedAt > watermark` 严格大于，恰等于水位的变更会被漏推（概率极低，服务端对被拒胜者有强制回传兜底；改 `>=` 会导致每次同步重复推送，弊大于利）。
- 断开插件后若部署环境变量里有 Key，`has_key` 仍为 True、卡片仍显示已连接（按设计，部署 Key 仍在；真要修需加“忽略环境 Key”开关，属新行为）。
- compose 的 `.env`/Key 透传方案未定（`env_file` 有版本兼容顾虑，透传哪些 Key 需用户定）。
- `APIError` 文案目前是英文，改文案涉及多处 UI/测试，未动。
- Coordinator `@MainActor` 已摘、buildMenu 已加兜底，但 Swift 6 complete 下最终结论仍以一次 Xcode 真机/模拟器编译为准，本机无法背书。

## 6. 测试

- `./run_tests.sh` 全量通过（358，含新增 `Backend/tests/test_risk_sweep_static.py` 11 个：翻译二次触发、桥接隔离与菜单兜底、三处 entitlements、工程文件漂移、scheme、备份上限、去重池上限）。
- 本轮是与另一条并行工作线（全文阅读能力）同一工作树提交的，测试数含该线的用例；提交时全量通过。
