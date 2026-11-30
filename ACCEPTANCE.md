# ScholarFeed 验收清单

> 14 项原文验收，逐项状态：**通过 / 部分通过 / 未通过**。状态截至 2026-11-30 D 组收尾（A/B/C 三组改动全部落地后，D 独立重跑验证）。证据只写 D 亲自跑过或读过代码确认的；凡写“未验证”即无证据，不谎报。
>
> 约定：**通过** = 有真实证据且无已知缺口；**部分通过** = 核心已实现且有测试/实测证据，但有明确未闭合缺口；**未通过** = 关键证据缺失或功能未实现。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科；切口是验证用的测试集，不是默认值。
>
> 本轮改动（2026-11-30）：A 组接线（feeds / OPML 导出 / health / search / 日报持久化）、B 组契约（订阅 UUID 映射、`/papers/{id}` 404、OPML 导入持久化到 iOS Store、启动读分享链接、抽取式摘要端点）、C 组排序与清洗（不规则复数、`trusted_source`、`effective_date` + `rank_papers`、标题清洗）、D 组收尾（OPML 导入接库、建表懒加载、`run_tests.sh`、去重 canonical 注释、文档刷新）。收尾轮（2026-11-30 晚）：适配器真实调用（Crossref/OSF 通，OpenAlex/S2 429 复现）、全量源普查（34 源）、真实多源去重（363→316）、enrich 接线、OPML 分组持久化、PDF 后端验证、deprecation 警告消除、AppIcon 与 Widget 接真实共享数据。真机反馈轮（2026-11-30）：用户在 Mac 上编译通过并装机实测后反馈假数据/不可自建/OPML 导入失败/Library 点不进，已逐项修完——出厂完全空白（示例数据全清、日报上下限删、内置轮询清）、分类与检索用户自建自删、OPML 导入根因修通、Library 四项可点进详情、AddFeed 落盘；用户 9 处 Xcode 修复原样合并，`ScholarFeed.xcodeproj` 入库。全量测试 `./run_tests.sh` **194 passed、0 warnings**（Backend 167 + EmailWorker 27）。真机反馈第二轮（2026-11-30）：用户装机后反馈新建分类提示词带示例、分类不能折叠、订阅点不进去、Today 订阅后仍空、已保存的检索保存后看不见，已逐项修完——新建分类提示词删示例、分类折叠/展开且状态持久化、订阅详情页新建并打通拉取全链路、Today 出现时自动刷新 + 后端失败回退本地 RSS + 拉空留中文原因、保存检索后清空搜索框并加说明文案；用户 4 处 Xcode 修复（`SampleData` static let、`AddFeedView` import SwiftData、`FeedsView` opmlExportContentType 加 nonisolated、`SearchView` savedSearches 改 @AppStorage Data + JSON）已原样合并在工作区，未覆盖。Swift 本轮同样只做静态检查，未编译。

日常 RSS 对照审计轮（2026-11-30）：按 Reeder / NetNewsWire / Feedly / Inoreader 的基础能力逐项审计（4 组并行只读审计，见 `Documentation/known-limitations.md` §7），修完基础功能缺口：订阅可编辑（改名/改 URL/改分类，换 URL 不换 id）、网站 URL 自动发现 feed、加订阅先验证拉取、Feeds 列表加全部刷新与下拉刷新、未分组与分类可拖动排序（分类排序持久化）、未读系统整条链路（拉取累加、点开标已读、全部已读、总数）、`StoredSubscription` 补 `unreadCount / lastCheckedAt / websiteURL / updateFrequency / lastError` 五列并持久化、收藏/阅读历史/下载索引/今日论文全部持久化（重启不丢）、列表行加摘要与来源、分享文章、应用内 Safari 打开原文、搜索语料扩宽 + 按订阅/分类筛选 + 排序切换、自定义标签增删改、RSS 图片解析与显示、Library 空状态升级、后端已读 API（`POST /papers/{id}/read` 等）、按订阅取文章（`GET /papers?subscription_id=`）、`PATCH /subscriptions/{id}`、健康检查进 beat（每 6 小时）+ 手动触发端点、标题相似度去重接进 ingest、日报名不拿旧文填充、订阅详情页拉取计入未读。以上 iOS 改动只做静态检查，未编译。全量测试 `./run_tests.sh` **214 passed、0 warnings**（Backend 187 + EmailWorker 27）。

独立检查轮（2026-11-30，全新一组，未参与实现，逐项读代码 + 跑测试验证）：查了日常 RSS 基础清单、本轮新增（通用 AI 接口、插件系统、订阅同步、BGTask、字体/外观、返回滚动位置、去重池 2000、SwiftData 迁移保护）与全部集成点（SettingsView 三入口、9 个新 Swift 文件在 pbxproj 的注册、project.yml 扩展排除、后端 ai/plugins 路由挂载、config 与插件 Key 无真实值、ai.md/plugins.md/sync.md 与代码一致性）。查出并当场修掉 3 个真实问题——(1) 后端插件“断开”不断开：`Backend/plugins/store.py` 的 `set_key()` 把粘贴 Key 镜像进 `os.environ`，`clear_key()` 只删内存不恢复镜像，断开后仍显示已连接（已复现确认），修法为记录镜像前原值、断开时恢复/删除，新增 2 个回归测试；(2) `iOS/project.yml` Tests target 整包编 `Core/`，与已提交 pbxproj（刻意排除 `AIConfig.swift` / `AIClient.swift` / `PluginRegistry.swift`）漂移，下次 `xcodegen generate` 会把引用 `KeychainHelper` 的 `AIConfig.swift` 编进测试包导致编译失败，已补 excludes（含两扩展的 `PluginRegistry.swift`）；(3) `Infrastructure/.env.example` 缺 `EXA_API_KEY` / `ZOTERO_API_KEY` / `ZOTERO_USER_ID` 空占位行，已补（无真实值）。另修正两处过期文档：`Documentation/known-limitations.md` §4e 的“269 passed + 1 failed（test_sync）”已过期（重跑 12 个同步测试全过），§7b 的“同步无调用方”与“滚动位置无显式保持”两条已不成立（同步调用链与 Today/详情页滚动恢复代码均已在），移入 §4f 并写清诚实范围（同步是启动/刷新时拉取合并、非实时推送；Library/Search/Feeds 列表仍靠系统默认保留）。其余集成点全部核对无误：SettingsView 三入口均已接上、9 个新文件在 pbxproj 各 target 均已注册、扩展已排除 `AIConfig`/`AIClient`、后端 ai 与 plugins 裸路由 + `/api/v1` 均已挂载、`AIConfig` 与插件 Key 均无真实值（测试只用 `test-key-not-real-12345` 假值）、三份新文档与代码一致（插件清单 iOS/后端 id 逐项对过，均为 exa/obsidian/zotero）。Swift 全部 37 个文件括号平衡核对通过（`RSSClient.swift` raw 计数 62/60 是字符串字面量里的花括号，剥离字符串后 60/60 平衡，不是真问题）。全量测试 `./run_tests.sh` **282 passed、0 warnings**（原 273 + Reader 真机反馈轮新增 9 个静态回归测试）。Swift 未在本机编译（本机无 Xcode，未装 xcodegen，无法跑 `xcodegen generate` 验证）。

插件找不到修复轮（2026-11-30，用户真机找过：插件入口找不到、列表里也没有三个，跟没做一样；另附清小字与选中即高亮，用户当日已定高亮做法为选中即高亮、不用复制粘贴桥梁）：四个根因逐项核实全部属实并全部修掉——(a) 入口埋在设置页第 4 个 Section、无数量无状态，修为顶部第一个 Section 带数量角标（如“3 个插件”，回设置时重读），设置页标题改中文“设置”；(b) 清单加载静默失败（`loadCatalogue()` 找不到/解析失败就返回 `[]`，列表只显示“暂无插件”），修为代码内置三条记录作 fallback（与 `Plugins.json` 内容一致）+ 列表里明确显示失败原因；(c) `refreshFromBackend()` 用后端列表整体替换本地列表，修为非破坏性合并 `mergeBackendPlugins()`（只合 enabled/connected 状态，永不删本地插件、永不替换成空、永不复活已删插件，空后端列表只记原因）；(d) 后端插件状态只存进程内存，重启恢复三个全关，修为新建 `plugin_records` 表（`Backend/models.py` 的 `PluginRecord`，`create_all` 覆盖），安装/开关/删除/自定义/非敏感配置全部写表、重启后恢复，Key 仍只存环境变量/进程内存、表里无 Key 列。iOS 端删除/开关/断开走 UserDefaults overrides，核实重启后还在。界面不再写“内置插件”四字。清小字：全库 `.font(.caption)` 93 处逐项过完，删 11 处（设置页 AI 解读与关于 footer、订阅来源整 Section、插件列表顶部长说明与自定义 footer、外观两处 footer 与预览说明、AI 设置两处说明、订阅编辑 id 说明、搜索页已保存检索 footer、Reader 抽取式摘要说明与“未核实”说明、Zotero 跳转绕弯说明、付费墙说明），其余缩成一句最短必要提示；数据性小字（来源/日期/作者/状态徽标）与失败原因、空状态指引、操作反馈全部留着。选中即高亮：摘要改走 UITextView 桥接（新文件 `iOS/Features/Reader/HighlightTextView.swift`，`UIViewRepresentable`，长按选中、菜单点“高亮”直接存 SwiftData，paperID + 选中文本 + UTF-16 偏移量，`Highlight` / `StoredHighlight` 新加 `rangeLocation` / `rangeLength` 可选列，文本里即时变黄，点黄字可看摘录、写笔记、删除；复制粘贴编辑器留作备用，不再教用户走旧路；摘要 only，翻译与 PDF 全文不在桥接范围）。再检查另查出：`iOS/Features/Reader/ReaderComponents.swift` 是磁盘上有、pbxproj 里没有的唯一 Swift 文件（f8f703a 轮漏注册），已补注册；`PluginRegistry.swift` 补进 Tests target（`project.yml` 的 Tests excludes 删掉这一项）。回归测试：`Backend/tests/test_plugin_fix_static.py` 新增 10 个、`Backend/tests/test_plugins.py` 新增 5 个、`iOS/Tests/PluginRegistryTests.swift` 新增 8 个 XCTest、`Backend/tests/test_db_init.py` 加 `plugin_records` 建表断言；全量 `./run_tests.sh` **297 passed**（原 282 + 新增 15）。Swift 只做静态检查（括号平衡、引用存在），未在本机编译（本机无 Xcode）。仍需用户在真机上复核：打开设置找插件 → 看到三个 → 开关删除各试一次 → 重启后检查还在 → 看各页面小字是不是干净了 → Reader 里长按选中摘要文字点“高亮”，文本变黄，点黄字写笔记、重启后还在；另先看桥接两个编译风险点（`Coordinator` 的 `@MainActor` 标注、`buildMenu(with:)` 的“高亮”菜单项是否随选中出现）。

## (1) OPML 导入导出 — 部分通过

- 证据：`Backend/adapters/rss/opml.py`（`parse_opml` / `export_opml`）；`POST /feeds/opml/import` 现解析**并持久化**为 `Subscription` + `SubscriptionSource`（D 组补线，`test_opml_import_persists_subscriptions`：导入 2 条后 `GET /feeds/` 列出 2 条、导出含 2 个 `xmlUrl`；二次导入 `imported: 0`、`skipped_existing: 2`）；`GET /feeds/opml/export` 导出库内真实订阅（A 组，`test_opml_export_roundtrips_db_subscriptions`）；iOS 导入调 `Store.upsertSubscriptions` 持久化（B 组，代码已读，未编译）；`seeds/seed_demo.py`（默认 dry-run，只打印 5 条公开演示源）；`test_opml.py` 通过。
- 缺口：导入/导出只在 SQLite TestClient 上验证，未在真实 Postgres 上跑过；`seed_demo.py --write` 非 dry-run 入库未执行过。已补：分组持久化（`StoredCollection`，`GET /feeds/collections`，收尾轮），重复导入按 URL 稳定 uuid5 去重（后端 `subscription_uuid_for_url` 与 iOS 同一推导）；真机反馈轮：iOS OPML 导入失败根因修通（security-scoped 访问权 + `.opml` 内容类型，`FeedsView`）、分类可新建/重命名/删除且删除时问清订阅去向、订阅删除写 SwiftData（编辑模式 `.onDelete` + 滑动删除）、新增 `POST /feeds/collections` 与 `DELETE /feeds/collections/{uuid}`、`DELETE /subscriptions/{id}`（后端，`test_blank_delivery.py` 12 个通过）；日常 RSS 审计轮：网站 URL 自动发现 feed（解析 `<link rel="alternate">` 再试 `/feed`、`/rss` 等，逐个真拉验证）、加订阅先验证再建、订阅可编辑（改名/改 URL/改分类，换 URL 不换 id）、OPML 导入保留空分类、导出保留 `sourceType` 与 `websiteURL`、订阅详情页拉取计入未读；以上 iOS 改动只做静态检查，未编译。

## (2) 识别解析 RSS/Atom/JSON Feed — 通过

- 证据：`adapters/rss/parser.py`；`test_rss_parse.py` 通过；Feed Health 抽测 10 条真实 URL 全部返回 HTTP 200 且 8 条解析出条目（见 (3)）。
- 缺口：无（解析层面）。全量普查未跑，见 (3)。

## (3) 检测失效订阅源及解析异常 — 部分通过

- 证据：`adapters/rss/health.py`（HTTP 状态、重定向、XML 形态、解析成功率、空/过期判定）；`GET /health/feeds` 现返回持久化的 `FeedHealth` 行（A 组，`test_feed_health_returns_persisted_rows`；`check_feed_health` 任务持久化有 `test_check_feed_health_task_persists_row`）；`test_feed_health.py` 通过；2026-11-30 全量普查 **34 个可实测源：ok 19、empty 6、rate_limited 5、error 4**（见 `Documentation/source-census.md`；arXiv RSS 6 分类全 empty，第四轮连续复现，应走 API；bioRxiv RSS 429、Europe PMC REST 两次 30 秒超时，需换出口复测）。
- 缺口：普查中 429/超时的源需换出口网络复测。已补（日常 RSS 审计轮）：健康检查已进 Celery beat（每 6 小时 `feed-health-6h`）并新增手动触发端点 `POST /health/feeds/check`；但 beat 本身仍未真实跑过。Feeds 列表页新增全部刷新按钮与下拉刷新；Today 非空时部分源失败会在列表顶部显示失败横幅（哪个源、什么原因）；行内显示上次检查时间。

## (4) 订阅真实 Google Scholar Alert — 未通过

- 证据：iOS 只给配置向导与官方入口（scholar.google.com），不代登、不存第三方密码；EmailWorker 有 `scholar` 解析器且 `scholar_alert_10.eml`（10 合 1 拆分）测试通过。
- 原因：**无真实 Scholar 提醒邮件跑通过**；Cloudflare 未部署、IMAP 未实测；“订阅真实 Alert” 的端到端链路（真实邮件 → 解析 → 入库 → iOS 可见）一条都没通。

## (5) 接收并拆解 PubMed/Scopus/WoS Alert — 部分通过

- 证据：解析器 `pubmed` / `scopus` / `wos` 均已实现，各有自造样本（`pubmed_alert_2.eml`、`scopus_alert_2.eml`、`wos_alert_2.eml`）与通过的测试（计入 EmailWorker 27 passed）。
- 缺口：全部只在自造样本上验证，**无真实邮件**；Scopus / WoS API 未验证；解析结果进库接线未做（`adapters/email/` 为占位，EmailWorker → 后端入库的交接未建）。

## (6) CNKI 可用订阅渠道实际验证与接入 — 未通过

- 证据：`parsers/cnki.py` 已实现，`cnki_alert_2.eml` 自造样本测试通过。
- 原因：CNKI **无公开 API/RSS**；解析器基于假设格式写成，真实邮件格式从未验证；无任何可用订阅渠道被实际验证或接入。

## (7) 解析期刊官网 TOC 邮件 — 部分通过

- 证据：解析器 `springer_nature_toc` / `elsevier_toc` / `wiley_toc` 已实现，各有自造样本与通过的测试；路由规则已处理 Elsevier 域共享与通用 TOC 主题的误判。
- 缺口：全部只在自造样本上验证，无真实 TOC 邮件；进库接线未做。

## (8) 订阅预印本平台 — 部分通过

- 证据：适配器 `arxiv`、`biorxiv_medrxiv`、OSF 已实现；EEG/BCI 切口验证跑过真实请求：arXiv API、bioRxiv API、Europe PMC REST（见 `Documentation/validation-eeg-bci.md`）；收尾轮逐个跑通真实查询：Crossref DOI 补全（`10.1038/nature12373`，200，0.69 秒）与 OSF（5 条，200）已通（见 `Documentation/validation-adapters.md`），共享 backoff（429 指数退避 2/4/8 秒，Retry-After 封顶 60 秒、超限 fail-fast）；OpenAlex / Semantic Scholar 在本机共享 IP 下 429 已复现（日额度耗尽），限流时返回明确 `RateLimitedError`、`health_check` 报 `rate_limited`，成功路径仍未验证；C 组补了 `trusted_source` 标志，可信源跳过严格主题过滤（`test_trusted_source_ranking.py` 通过，NBER 等可信源不再被误滤）；OPML 导入以用户自己的 OPML 文件为准，出厂不预置。
- 缺口：OpenAlex / Semantic Scholar 成功路径未验证（需部署方 mailto / 免费 Key / 换出口）；Research Square / SSRN 为 NEEDS_AUTH 未验证。

## (9) 跨来源去重与版本关联 — 部分通过

- 证据：后端为 canonical：`deduplication/dedup.py`（DOI/PMID/arXiv 精确 + 标题相似度 rapidfuzz，C 组修掉误合并——不同 DOI 永不合并，`test_differing_dois_never_merge`）+ `ingestion/dedup_preprocess.py`（批次内精确去重，`clean_doi` / `clean_arxiv_id` 唯一定义处）；`test_doi_dedup.py`、`test_title_similarity.py` 通过；`PaperVersion` 关联预印本/正式版（不合并、不删除）；iOS `Core/Deduplication.swift` 只做本地轻量精确键去重，注释已写明后端为 canonical、不得自立相似度规则（D 组）；排序侧 C 组补了 `effective_date` + `rank_papers`（无日期论文不再被降级，`test_undated_paper_is_not_demoted`）。
- 缺口：标题相似度去重与版本关联在真实池里 0 触发（池里无改写型重复、无预印本/正式版配对），正确性目前只由合成测试覆盖，待后续有这类数据的池子再验；`paper_ids` 的版本关联未端到端验证。真实多源去重已跑：三轮池 363 条 → 316 条，去除 47（重复率 12.9%，跨轮 20 条），见 `Documentation/validation-dedup-real.md`；顺带修了预印本（仅 arXiv ID）与正式版（仅 DOI）被误合并的问题，现走 `link_versions` 只关联、不合并。已补（日常 RSS 审计轮）：标题相似度去重已接进 ingest（`writer.py` 的 `store_paper` 在 DOI 精确去重之后跑 `is_duplicate`，改写型重复不入库、预印本/正式版只关联不合并，`test_wiring_gaps.py` 覆盖）。

## (10) 查看/收藏/搜索/阅读论文 — 部分通过

- 证据：iOS 七个功能区（Today / Feeds / Library / Reader / Search / AddFeed / Settings）代码完整；`Paper` 模型、收藏（Bookmark）、阅读状态（ReadingState）、本地搜索（`SearchEngine.swift`）均已实现；后端 `GET /search` 已接库（A 组，`test_search_hits_title_word_only`；`mode=semantic` 明确报不可用、不编结果）；`GET /subscriptions/` 返回 iOS 形状（B 组：UUID id + `feedURL`，`test_subscriptions_ios_shape`）；`GET /papers/{id}` 查不到返回 HTTP 404（B 组，`test_get_missing_paper_returns_404`）；抽取式摘要端点 `GET /papers/{id}/summary` 已通（B 组，只复用摘要原句、不调 LLM，`test_summary_*` 4 个通过），Reader 已接该端点；分享扩展链接启动时由主 App 读取（B 组，`consumePendingSharedURL`，代码已读）。真机反馈轮（2026-11-30）：出厂完全空白（`SampleData` 全清、`AppState` 三数组初始为空、日报上下限删、`refreshToday()` 只拉真实订阅）；Search 预设“常用检索”已删，改成用户自建/自删的已保存检索（`@AppStorage("savedSearches")` 存 JSON 编码的 Data，字符串数组存不住，见第二轮）；第二轮补了保存后清空搜索框（列表立即可见）与一句说明文案；Library 收藏/离线 PDF/标签/阅读历史四项均可点进详情列表再点进 Reader；“值得精读”点进 Reader 的链路已核对（`selectedPaper` → `ContentView` 的 `.sheet(item:)`，无清空、无 sheet 冲突）；AddFeed 添加订阅现写 SwiftData；以上均只做静态检查。
- 缺口：iOS **用户已在 Mac 上编译通过（2026-11-30，编译无 bug），但真机全功能走查未完成**；前后端联调只到 TestClient 级，未在真机/模拟器上跑通。收尾轮补了 AppIcon（`Assets.xcassets`，深墨蓝底 + 白色书签，18 张全尺寸）与 Widget 接 App Group 真实共享日报（无数据显“暂无今日日报”），启动时从 SwiftData 恢复已存订阅；均只做静态检查，未在本机编译。已补（日常 RSS 审计轮）：未读系统整条链路（刷新时新增论文累加未读、点开标已读、全部已读、总数）、收藏/阅读历史/下载索引/今日论文全部持久化（重启不丢）、列表行加摘要与来源、分享文章本身、应用内 Safari 打开原文、搜索语料扩宽到今日+收藏+历史并加按订阅/分类筛选与排序切换、自定义标签增删改、RSS 图片解析与显示、Library 四处空状态升级为可点下一步的 `ContentUnavailableView`；以上 iOS 改动只做静态检查，未编译。

## (11) PDF 管理与离线阅读 — 部分通过

- 证据：后端 `PDFAsset` 模型（仅开放获取来源）；iOS Reader 有 PDF 入口与 BibTeX 导出代码；本地 RSS 模式可离线读已缓存内容。收尾轮后端部分已验：arXiv 公开 PDF 2 篇（1706.03762，15 页；2005.14165，75 页）下载/缓存/元数据提取通过，见 `Documentation/validation-pdf-backend.md`，`ingestion/pdf_assets.py`（50 MiB 上限、非 PDF 拒绝落盘、缓存命中不发网络）。
- 缺口：未在真机验证；PDF 下载/缓存/离线阅读全流程未端到端跑过。已补（日常 RSS 审计轮）：离线 PDF 列表不再依赖内存索引，启动时扫描 Documents 目录重建；离线列表与 Reader 里均可删除已下载文件。

## (12) 后端持续更新并接收 iOS 推送 — 未通过

- 证据（已变好的半边）：`generate_daily_digest` 已接 DB 取数并持久化 `Digest` 行（A 组，`test_generate_daily_digest_persists_digest`：3 篇入库、同日二次运行不重复；空库也持久化）；Celery beat 已配置（日报 08:30、`poll_tier1` 每小时）；日常 RSS 审计轮补了健康检查 beat 项（每 6 小时）与手动触发端点，并改掉日报拿旧文填充的行为（窗口内无新文就出明确写“今日暂无新论文”的空日报）。
- 原因（仍未通过）：**持续更新从未真实跑过**（`docker compose up` 未跑、beat 未启动）；**推送完全未实现**（`notifications/apns.py` 为占位，调用即抛 `APNsNotConfigured`，无 APNs 凭证）。

## (13) 所有订阅适配器具备真实样本与自动化测试 — 部分通过

- 证据：Backend pytest **187/187 通过**、EmailWorker pytest **27/27 通过**，合计 **214 passed、0 warnings**（`./run_tests.sh`）；API 路由已有测试（A 组接线回归、含 OPML 导入；B 组契约回归 7 个；C 组排序回归；D 组建表回归 2 个）；收尾轮新增 45 个测试：适配器真实调用回归 13 个（录制 fixture，不打真实网络）、真实多源去重 9 个、enrich/写库/分组 16 个、PDF 7 个；真机反馈轮新增 12 个（`test_blank_delivery.py`：通用 OPML 解析导入与二次导入不变、空状态端点、分组自建/删除、订阅删除、空库日报、无预设定时轮询）；真机反馈第二轮新增 4 个（`test_subscription_detail_flow.py`：通用 OPML 解析后订阅带 feedURL 与二次导入不变、mock RSS 拉取有文章、Today 拉空返回失败原因而非静默空）；日常 RSS 审计轮新增 20 个（`test_wiring_gaps.py`：已读标记/全部已读/未读数、按订阅取文章、`PATCH` 订阅、健康检查触发、标题相似度去重、空日报不含旧文）；EmailWorker 有 11 封自造样本；RSS 解析、OPML、去重、Crossref 退避均有测试；Starlette deprecation 警告已消除（`httpx2` 依赖升级，非屏蔽）。
- 缺口：“真实样本”只部分成立——Crossref/OSF 有录制真实响应 fixture，其余仍为自造样本；OpenAlex / Semantic Scholar 成功路径无真实样本；iOS XCTest 未编译、未跑过。

## (14) 所有核心功能在 iPhone 真机验证通过 — 未通过

- 原因：**真机全功能走查未完成**。用户已在 Mac 上用 Xcode 编译通过（2026-11-30，编译无 bug）并装机实测、反馈了一轮问题（本轮已逐项修完，见 (1)(10)）；但本轮改动后的重新编译与真机复核仍待用户做，后端未跑过 docker，真机联调从未完整进行。
- Reader 真机反馈轮（2026-11-30，用户装机后第二轮反馈，本轮已逐项修完，iOS 只做静态检查，未编译）：点进 Reader 一直转（摘要无超时无失败态，修为 20 秒超时 + 失败中文原因 + 重试按钮，加载态分开，`.task(id: paper.id)`）；标题/摘要没封装（拆成 PaperHeaderView / PaperMetaView / AbstractView，缺字段兜底“作者未知”“日期未知”“暂无摘要”，长文本换行不截断）；••• 菜单没反应（原来根本没有 ••• 菜单，三个操作是内联按钮且各有静默失败路径，现工具栏有真的 `ellipsis.circle` 菜单，下载/PDF/打开原文先校验再执行，不可用时给中文原因，下载有进度、PDF 先下载再打开、DOI 先编码）；高亮与笔记乱（摘录/笔记拆成独立编辑器组件，可编辑可删除，整篇笔记补 `StoredPaperNote` + Store 方法 + Schema 注册，全部走 SwiftData）。回归测试 `Backend/tests/test_reader_static.py` 新增 9 个，全量 `./run_tests.sh` **282 passed**（原 273 + 新增 9）。真机复核清单见 `Documentation/known-limitations.md` §1 第 2 行与 §4g。

## 汇总

| 状态 | 项 |
|---|---|
| 通过 | (2) |
| 部分通过 | (1)(3)(5)(7)(8)(9)(10)(11)(13) |
| 未通过 | (4)(6)(12)(14) |

**一句话结论**：A/B/C/D 收尾轮把云端能做的都做完了——feeds、OPML 导入导出与分组持久化、health、search、日报持久化、订阅 UUID 契约、404、摘要端点、enrich 接线、PDF 后端、去重与排序机制、适配器真实调用、34 源普查、真实多源去重；真机反馈轮又把用户装机后指出的问题逐项修完——出厂完全空白、分类与检索用户自建自删、OPML 导入根因修通、Library 四项可点进详情、AddFeed 落盘；真机反馈第二轮又修完新建分类提示词、分类折叠、订阅详情页、Today 自动刷新与失败原因、已保存检索可见性；日常 RSS 对照审计轮又按 Reeder / NetNewsWire / Feedly / Inoreader 的基础能力逐项补齐——订阅编辑、feed 自动发现、加订阅验证、未读系统、五列持久化、收藏/历史/下载/今日缓存、分享与应用内浏览、搜索筛选排序、标签增删改、图片显示、后端已读与 PATCH 接口，214 个测试 0 警告全过；独立检查轮又修掉插件断开不断开、project.yml 与 pbxproj 漂移、.env.example 缺插件 Key 占位 3 个问题，全量 273 通过；Reader 真机反馈轮又修完一直转、标题摘要封装、••• 菜单没反应、高亮笔记乱四项，全量 282 通过（新增 9 个静态回归测试）；iOS 改动只做静态检查，未编译。剩下的全部是必须在真实环境或由用户提供东西才能做的事（本轮改动后重新编译、真机复核、docker + Postgres、beat 实跑、APNs、真实邮件、Cloudflare、OpenAlex/S2 的 mailto/Key、Scopus/WoS/CNKI），一项都没法在云端代替。下一步不是再写代码，是请用户在 Mac 上重新编译、装机、按 `Documentation/known-limitations.md` §1-2 的复核清单走一遍，清单见 §1 与 §2（4–6 行）。

## 第一档能力（全文 + AI 深讲接全文 + 问答 + 图表，2026-11-30）

- 全文阅读：Reader 新增“全文”区（摘要下面、AI 解读上面）。优先级：RSS 自带 `content:encoded` → arXiv HTML → Europe PMC / PMC 全文 → 开放 PDF → Exa contents 兜底；付费墙拿不到的只显示摘要并给原因，不编正文。全文按论文缓存 7 天（后端 `FullTextCache` 表 + iOS UserDefaults），重复点开不重复拉；加载 30 秒超时 + 失败中文原因 + 重试。详见 `Documentation/fulltext.md`。
- Exa 真正接进阅读流程：此前 Exa 只在清单里有条目、适配器在、无任何生产调用。本轮新增两个真实调用点：全文管线 (a)–(d) 全部失败时调 `get_contents` 兜底（`Backend/ingestion/fulltext.py` 的 `_fetch_via_exa`）；`POST /plugins/exa/search`（与 `/api/v1/plugins/exa/search` 双挂）供 Reader“用 Exa 找相关全文”。未接 Key 时 502 + 中文原因（去设置 → 插件 → Exa 接 Key），不报 404、不编结果。
- AI 深讲接全文：`POST /ai/interpret` 传 `paper_id` 时自动读全文缓存，有全文 basis=full_text，无全文方法/验证字段强制“未核实”（AIClient 解析层 + 路由层双层保障）；quotes 必须逐字出自提供的文本，否则丢弃。
- 就这篇问答：`POST /ai/ask`，只根据本篇全文/摘要回答，答不出返回“这篇论文里没提到”；响应含 answer、quotes、basis、model。手动触发，后端无任何自动调用。
- 图表单独看：`GET /papers/{id}/figures` 从全文 HTML 提 img/figure/table，Reader 里列出图/表，点一张全屏捏合缩放看；没有图表时写明，不编。
- 测试：全量 `./run_tests.sh` **348 passed**（Backend 321 + EmailWorker 27），新增全文 25 + AI 全文问答 22 + Exa 搜索路由 4，全部 mock 网络，无真实 Exa/模型调用进测试。iOS 只做静态检查（43 个 Swift 文件括号平衡），未编译。
- 未推：风险扫查轮正在同一棵树上改动（project.pbxproj/project.yml/Info.plist 等未提交），本轮代码与测试已做完、未提交、未推送；待风险轮推完、本地同步到最新 main 后再推本轮，不覆盖风险轮改动。（后注：风险轮收尾时已与本轮同一棵树提交推送，本地 d6debda、GitHub main 2b3d23cf，全量 358 通过，工作树干净。）
- 诚实局限：开放 PDF 提文字当前休眠（requirements 里无 pypdf/pdfminer 等库，刻意不引入重依赖），PDF 正文实际走 Exa contents 兜底；全文 ≤12000 字复用高亮桥接，超长改普通 Text（UITextView 在 ScrollView 里算超长文本高度很慢）；全文与摘要高亮共用同一篇的列表，同一句话在两处出现时可能两处都着色。

## 第二档 + 第三档能力（引用链 + 跨篇对比 + Zotero 双向 + Obsidian 导出 + 稍后读 + 阅读进度，2026-11-30；多设备同步用户明确不做）

- 引用和参考文献：Reader 新增“引用”区（图表区之后），分“参考文献 / 被引”两栏。`GET /papers/{id}/references` 与 `GET /papers/{id}/cited_by`，数据走 Crossref 的 references（OpenAlex referenced_works 兜底）与 OpenAlex cited_by；OpenAlex 429 时指数退避（2/4/8/16 秒，Retry-After 优先，总等待上限 60 秒），失败返回 source_unavailable + 中文原因，不编引用；无 DOI 且无 OpenAlex id 时写未核实；成功结果内存 TTL 缓存 7 天、失败不缓存。点其中一篇先按 DOI 查库，库内有直接进 Reader，没有留原文链接。详见 `Documentation/citations-compare.md`。
- 跨篇对比：Library 收藏列表点“选择”，选 2–5 篇点“对比”，开一张五列表（研究问题、方法、数据、结果、局限，行为各篇）。`POST /ai/compare`，走既有通用 AI 接口；每格带出处 quotes（必须逐字出自本篇文本，别篇 quote 与编造 quote 一律丢弃，该格写“未提及”）；同一组 paper id 的 SHA-256 作 comparison_id，后端内存缓存 7 天、iOS UserDefaults 缓存 7 天，重复请求不重复调模型。手动触发。详见 `Documentation/citations-compare.md`。
- Zotero 双向：Library 新增“Zotero 同步”入口页。`GET /plugins/zotero/status`、`POST /plugins/zotero/pull`、`POST /plugins/zotero/push`，走已有 `Backend/plugins/zotero.py` 适配器。拉回按 collection/最近更新取条目，写进 Library 收藏并标来源 Zotero；推送把本地选中的论文（含标题/作者/年份/DOI/摘要）推到文库，笔记可推成子 note；冲突按 updated_at 最新者胜、平局归远端，冲突列表逐条提示、不静默覆盖。未接 Key 或未填 user ID 时 502 + 中文原因（去设置 → 插件 → Zotero 接 Key）。详见 `Documentation/zotero-obsidian.md`。
- 笔记导出到 Obsidian：Reader ••• 菜单新增“导出到 Obsidian”。导出前确认 vault 与文件名（默认“论文标题-年份.md”，非法字符清洗、100 字符上限）；Markdown 含标题/作者/年份/DOI/原文链接/摘要/高亮列表（含笔记）/文章笔记/AI 解读六字段，缺失段落写“未提供”；走 obsidian://new 打开或新建笔记；未装 Obsidian、未填 vault、生成链接失败均给明确中文原因；导出内容里无 Key。详见 `Documentation/zotero-obsidian.md`。
- 稍后读队列：新 SwiftData 模型 `StoredReadLater`（paperID 唯一、addedAt、来源 today/library），与收藏互不干扰（进队列不自动收藏，收藏也不进队列）。Reader 工具栏与论文行可加“稍后读”；Library 新增“稍后读”分区页（左滑移出队列或标为已读）；Today 顶部入口行显示队列篇数。队列持久化、重启后还在，只存本地。详见 `Documentation/readlater-progress.md`。
- 阅读进度与预计时间：每篇按全文/摘要字数给预计时间（中文约 400 字/分钟、英文约 200 词/分钟，UI 上写明“约 X 分钟”）；进度按 paperID 存 UserDefaults（0–1 + 最后阅读时间），Reader 打开时用 5 个离散锚点滚回上次附近位置；进度 ≥0.95 标已读。进度只存本地，不上传、不进后端；多设备同步不做（用户明确）。详见 `Documentation/readlater-progress.md`。
- 测试：全量 `./run_tests.sh` **459 passed**（424 + 细节轮新增 35，全部在 `Backend/tests/test_backend_detail_fixes.py`：后端错误中文表、Retry-After 60 秒封顶、订阅 URL 密码剥离、AI 解读/问答缓存等；原 4 项失败已处理，见下节），全部 mock 网络，无真实 Crossref/OpenAlex/Zotero/模型调用进测试。另实测验证：sqlite 冒烟下新路由均已挂载——zotero/status 200 未连接中文原因、未知 DOI 引用 404、compare 1 篇 400。iOS 只做静态检查（54 个 Swift 文件括号平衡，剥离字符串/注释/多行字符串后计数），未在本机编译；4 个新 Swift 文件已注册进 pbxproj（`UserFacingErrors.swift`、`OnDeviceAvailability.swift` 进 app + Tests target，`SFDateFormatting.swift` 只进 app target，`OnDeviceAvailabilityTests.swift` 只进 Tests target；Widget/Share 扩展未引用这三份 helper，按规则不编进扩展），project.yml 用目录 glob，regenerate 时自动拾取。
- 诚实局限：OpenAlex 在共享 IP 上曾 429，只能优雅降级、不能保证该源可用；Crossref 引用质量取决于出版社是否 deposit 结构化 reference，只有 unstructured 文本的条目原样保留、不解析作者/年份；对比与引用缓存后端是进程内存、重启即失（iOS 侧 UserDefaults 缓存 7 天可顶一层）；Zotero 拉回条目只有年份、publishedAt 留空不虚构日期，本地论文无编辑时间戳、本地改过笔记/高亮可能漏判冲突；阅读进度恢复是 5 个离散锚点的“附近”，不是精确到行，且一次会话内只增不减。

## 细节打磨轮（2026-11-30；五组并行 + 独立整合收尾）

- 后端细节：`Backend/api/errors.py` 新增中文错误表（`PAPER_NOT_FOUND` 等 9 项 + 同步拒绝原因），8 个路由 + `main.py` 引用；未处理异常与 Pydantic 校验失败分别挂全局处理器，500 只回固定中文、不回堆栈；Retry-After 封顶 60 秒统一走 `adapters/base.py` 的 `backoff_delay`（arXiv / Crossref / OpenAlex / 引用链四处，整合轮把引用链自写的封顶逻辑改成复用 base，行为不变）；订阅 URL 入库前 `normalize_feed_url` 剥离嵌入密码（只留用户名），读出时 `sanitize_url` 再剥一次；AI 解读/问答成功结果内存缓存 7 天（失败不缓存），对比同款缓存已在第二档。
- iOS 错误处理：`iOS/Core/UserFacingErrors.swift` 新增（`userFacingMessage`：中文 `LocalizedError` 优先、URLError 按码映射中文、解码失败中文、兜底中文；不拼 `error.localizedDescription`）；`DOIURL`（DOI 按 `/` 分段编码，`?`/`#` 也编码）与 `SafeURL`（非法字符 URL 编码重建）全库调用；删除（分类/订阅/标签/离线 PDF）均有确认框；搜索 300ms 防抖且取消旧 Task。
- iOS 界面与术语：导航标题全中文；日期显示统一走 `SFDateFormatting`（纯日期 `.abbreviated` + 强制 `zh_CN`，时间戳当日只显时间、跨日带日期）；预计时间文案改为“约 X 分钟”（“约”即估算，不再另加“（估算）”），无全文文案改为“暂无全文，无法估算阅读时间。”；DOI 编码从 ReaderView 内联实现抽到共用的 `DOIURL.encodedPath`。
- Apple Intelligence 两追加项：`OnDeviceAvailability.swift` 按 `SystemLanguageModel.Availability` 三种原因分别给中文原因与下一步（设备不支持 / 未打开开关 / 模型没下好，另有未知与系统不支持两兜底）；设置页 AI 引擎区加状态行（可用 / 不可用 + 原因 + 怎么办）与“重新检查”按钮；Reader 设备端失败时按 `OnDeviceFallback` 给兜底按钮（API 已配齐则“改用通用 API 模型解读”，未配齐则“去设置里配通用 API 模型”，API 引擎被关掉时不给兜底、不自动换引擎）。另附根因复核结论：App 侧无根因（真机报错前缀证明已走到 availability 判断；无 PBXFrameworksBuildPhase 是正常的，系统框架靠 import 自动链接；部署目标 iOS 26.0 与 SDK 一致；原生 App 不需要额外 entitlement/Info.plist 键），剩余只能是系统侧“模型没交给第三方 App 用”或 iOS 26 初版问题，等真机看状态行定性。
- 整合轮独立检查修掉的问题（3 项）：(1) pbxproj 注册初版把 6 条 Sources 记录写到了 `files` 列表之外（`ins` 逻辑把文本接在锚点后而非插入列表内），导致 2 个风险扫查静态测试失败，已还原重做并逐项计数核对（FileReference 4/4/3/3 处、BuildFile 每项 2 处、4 个 Sources 相位 App 48 / Tests 16 / Widget 10 / Share 10）；(2) 引用链 `_backoff_seconds` 自写 60 秒封顶，与 base.py 重复，改为复用 `backoff_delay`（测试 `test_backoff_delay_capped_at_60` 仍过）；(3) 两处旧静态测试断言了已改掉的行为（Reader DOI 内联编码、预计时间“（估算）”文案），按新行为更新测试并写清原因。另核实：`AIClient.swift` 的 `endingWithPeriod` 定义存在（此前某组汇报称缺失是误报）；54 个 Swift 文件括号平衡（剥离字符串/注释/多行字符串后计数）；`PluginNotConnectedError` 的 `str(e)` 在三个调用点均为中文构造消息，不漏英文；`health.py` / `search.py` 不抛 HTTPException，无需引用 errors 表。
- 测试：全量 `./run_tests.sh` **459 passed、0 failed**。新增 `iOS/Tests/OnDeviceAvailabilityTests.swift`（14 个 XCTest：三原因文案、状态行、兜底决策）只做静态核对，未在本机跑（无 Xcode；XCTest 不进 pytest 计数）。
- 仍未做的三项（与第二档收尾时一致，未变）：docker `.env`/Key 透传与 beat 拆分；同步水位服务端单调序号；插件 store 双引擎合并与鉴权体系。
