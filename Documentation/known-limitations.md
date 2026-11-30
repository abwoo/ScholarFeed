# 已知限制与未验证项

> 截至 2026-11-30 日常 RSS 对照审计轮。本文件只列事实：凡写“未验证”的，都是亲自确认过没有证据的；凡写“已修”的，证据在 `ACCEPTANCE.md` 与各测试文件里。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。
>
> 验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科。切口只是验证用的测试集，不是产品默认值。

## 1. 留给用户在 Mac 上做的事（全部需要真实环境，云端做不了）

按依赖排序：先 1–4 跑通后端与 App，再 5–7 跑通邮件与推送。

| # | 事项 | 需要什么 | 闭合条件 |
|---|---|---|---|
| 1 | iOS 编译 | Mac + Xcode 26（`cd iOS && xcodegen generate`，需先 `brew install xcodegen`） | `⌘R` 跑起来、`⌘U` 跑通 iOS 测试（4 组）。**用户已在 Mac 上编过两轮（2026-11-30）：第一轮 9 处 Xcode 修复已合并；第二轮又编出 16 条错（见 §7f），已逐条修完推库，需拉最新 main 重新编译一次** |
| 2 | iPhone 真机验证 | 真机 + 开发者账号（免费个人账号可先跑通调试） | 真机走查 Today → Feeds → Reader 全流程，确认 (14)；**并复核本轮真机反馈修复**：空状态 → 导 OPML → 建分类/删订阅 → 点“值得精读”进 Reader → Library 四项点进详情 → 搜索保存/删除检索；**再复核 Reader 真机反馈轮（2026-11-30，见 §4g）**：点文章进 Reader 看转圈与标题摘要 → 点 ••• 逐个试离线下载/阅读 PDF/打开原文 → 选中一段文字做高亮、写笔记、重启后检查还在不在；**再复核日常 RSS 审计轮**：加订阅 → 刷新 → 看未读 → 点文章 → 标已读 → 收藏 → 搜索 → 重启后检查（订阅/分类/已读/收藏/保存检索/折叠状态都在）；**再复核插件找不到修复轮（2026-11-30，见 §4h）**：打开设置找插件 → 看到三个 → 开关删除各试一次 → 重启后端与 App 后检查还在 → 看各页面小字是不是干净了 → Reader 里长按选中摘要文字点“高亮”，文本变黄，点黄字写笔记、重启后还在 |
| 3 | `docker compose up` | 有 docker 的机器；`cp Infrastructure/.env.example Infrastructure/.env`（只填占位，不写真实 Key） | `docker compose up --build`，四服务（api / worker / postgres / redis）健康 |
| 4 | 后端真实启动 + 建表懒加载验证 | 同 3；Postgres 就绪 | `curl localhost:8000/health` 200；`GET /feeds/` 200 且建表已由首次 DB 请求自动完成（`api/deps.py` 懒加载，只在 SQLite 上测过，Postgres 上须复核一次）；`seed_demo.py --write` 跑一次并核对入库 5 条 |
| 5 | Celery beat 实跑 | 同 3；Redis 就绪 | beat 启动后 08:30 日报真实生成且 `Digest` 行入库；`poll_tier1` 每小时轮询有日志；`feed-health-6h` 每 6 小时扫一遍已启用订阅源并写 `FeedHealth`（2026-11-30 后端接线轮新增，可用 `POST /health/feeds/check` 手动触发验证） |
| 6 | 真实邮件验证 | 用户提供真实提醒邮件（逐源转发一封即可：Scholar / PubMed / Scopus / WoS / TOC / CNKI 各一封） | 10 个解析器逐个在真实邮件上跑通，格式与自造样本不一致处以真实邮件为准修正 |
| 7 | Cloudflare 部署 + IMAP 实测 | Cloudflare 托管域名 + 转发/目标地址；邮箱 IMAP 授权 | `cloudflare_worker.js` 部署后真实邮件到达并解析入库；IMAP 拉取实测通过 |
| 8 | APNs 推送 | Apple 开发者账号（$99/年）+ .p8 密钥 + key id + team id | `notifications/apns.py` 接入真实发送，日报就绪推送到达真机 |

## 2. 未验证（不依赖 Mac 也能做，但还没做）

| # | 事项 | 现状 | 闭合条件 |
|---|---|---|---|
| 1 | 适配器真实网络调用 | 2026-11-30 EEG/BCI 切口验证已跑过真实请求：PubMed、arXiv API、bioRxiv API、Europe PMC REST、JNE RSS、Nature 主刊/主题 RSS（见 `Documentation/validation-eeg-bci.md`）；Crossref（DOI 补全）与 OSF 已于 2026-11-30 跑通真实查询（见 `Documentation/validation-adapters.md`）；OpenAlex / Semantic Scholar 在本机共享 IP 下 429 已复现（日额度耗尽，`Retry-After` 约 17 小时），限流时返回明确 `RateLimitedError` 且 `health_check` 报 `rate_limited`，但成功路径仍未验证 | OpenAlex / Semantic Scholar 在部署方 mailto / 免费 Key / 换出口后重验成功路径 |
| 2 | 全量订阅源普查 | ✅ 2026-11-30 已跑：34 个可实测源，ok 19、empty 6、rate_limited 5、error 4（见 `Documentation/source-census.md`）；新增 DEPRECATED：RePEc NEP 与 QJE 猜测地址（404，无可用替代） | 定期复查；bioRxiv RSS 429 与 Europe PMC REST 超时需换出口网络复测 |
| 3 | 真实多源去重 | ✅ 2026-11-30 已跑：/tmp 临时库 363 条 → 316 条，去除 47（重复率 12.9%，跨轮 20 条）；标题相似度与版本关联在真实池里 0 触发（见 `Documentation/validation-dedup-real.md`） | 待后续有改写型重复/版本配对的池子再验标题相似度与版本关联 |
| 4 | Scopus / WoS API | API 未验证；解析器只有邮件样本 | 机构授权 Key + 真实 API 调用 |
| 5 | CNKI | 无公开 API/RSS；解析器基于假设格式 | 用户发一封真实 CNKI 提醒邮件验证格式（见 §1-6） |
| 6 | IEEE / ScienceDirect / Research Square / SSRN | 全部 NEEDS_AUTH，无 Key 未验证 | 各自的 API Key / 机构授权 |
| 7 | PDF 全流程 | 后端部分 ✅ 2026-11-30 已验：arXiv 公开 PDF 2 篇下载/缓存/元数据提取通过（见 `Documentation/validation-pdf-backend.md`）；真机离线阅读仍未验 | 真机下载/缓存/离线阅读跑通 |

## 3. 本轮已修（2026-11-30 A/B/C/D，测试通过，从本文件移除的旧项）

- `GET /feeds/`、`GET /feeds/opml/export`、`GET /health/feeds`、`GET /search` 全部接库（A 组，`test_wiring.py`）；`POST /feeds/opml/import` 解析并持久化（D 组，二次导入按 URL 去重）。
- `generate_daily_digest` 接 DB 取数并持久化 `Digest` 行，同日二次运行不重复（A 组）。
- `GET /subscriptions/` 返回 iOS 形状：UUID id + `feedURL`（B 组，`subscription_uuid` 为 uuid5 稳定映射，`db_id` 保留整数主键）。
- `GET /papers/{id}` 查不到返回 HTTP 404（B 组）；抽取式摘要端点 `GET /papers/{id}/summary` 已通，只复用摘要原句、不调 LLM（B 组）。
- iOS：OPML 导入调 `Store.upsertSubscriptions` 持久化（B 组）；启动时读分享扩展的 `pendingSharedURL`（B 组）；Reader 接摘要端点（B 组）。
- 建表：`init_db()` 曾无调用方且无 Alembic，现由 `get_db()` 首次 DB 请求时建表一次（D 组，`test_db_init.py`）；仍需在 Postgres 上复核（见 §1-4）。
- 去重 canonical：后端 `deduplication/dedup.py` 为准，iOS `Core/Deduplication.swift` 只做本地轻量精确键去重，注释已写明（D 组）；删掉两个零引用的小函数（`adapters/registry.py:registered_types`、`EmailWorker/router.py:explain_route`）。
- 测试调用：`./run_tests.sh` 一条命令跑全量（首次自动建 `./.venv` 并装依赖），全新 venv 实测 **133 passed**；不要再用 `PYTHONPATH=... python3 -m pytest`。
- 分类机制（2026-11-30 早轮）：无内置簇、用户自定义簇（数据）+ 来源学科标签（`discipline_map.json`）+ 词边界/最长短语优先 + 未命中归 Uncategorized；C 组补了不规则复数数据文件 `irregular_plurals.json`（matrix → matrices 等已覆盖，`test_irregular_plurals_*` 通过）。仍在的诚实局限：覆盖率取决于用户定义的簇和来源的学科标签；来源层面已确定主题的拉取仍建议不要再过严格标题/摘要词过滤。

## 4. 已知功能缺口（代码里明确标出的占位，未修）

- `GET /search` 的 `mode=semantic` 明确报 `semantic_available: false`、不编结果：无 embedding 提供方，需接向量模型后才可用（不是 bug，是诚实缺口；小而美原则：不为“修掉”而塞本地重模型）。
- `EmailWorker/forwarder.py` 的 IMAP 拉取路径存在，但 `worker.py` 入口不经过它；IMAP 实测（§1-7）时再决定接线方式。
- 语义搜索与推送之外的占位：`notifications/apns.py`（见 §1-8）、`adapters/email/`（薄接口占位，解析在 EmailWorker）。
- 本轮新发现的遗留风险（已记录，未修）：Crossref 自身的 `backoff_delay` 仍无上限采用 Retry-After（与已修的共享 backoff 同类风险；见 `Documentation/validation-adapters.md` §3.1）；订阅稳定 id 需注意——旧 `subscription_uuid` 是按整数 db id 推导的（B 组契约，未动），URL 稳定 id 是新增的 `subscription_uuid_for_url()`（`scholarfeed:subscription:url:<url>`），两者并存，iOS 与后端用同一推导。

## 4a. 本轮已修（2026-11-30 收尾，测试通过，从 §2/§4 移除的旧项）

- 适配器真实调用：Crossref（DOI 补全）与 OSF 已跑通真实查询（见 `Documentation/validation-adapters.md`）；OpenAlex / Semantic Scholar 在本机共享 IP 下 429 已复现，限流时返回明确 `RateLimitedError`、`health_check` 报 `rate_limited`，成功路径仍未验证（需部署方 mailto / 免费 Key / 换出口）；共享 backoff 的 Retry-After 封顶 60 秒、超限 fail-fast（此前 OpenAlex 的 `Retry-After: 62177` 会让调用睡 17 小时，已修）。
- 全量订阅源普查与真实多源去重：见 §2-2、§2-3；去重顺带修了预印本（仅 arXiv ID）与正式版（仅 DOI）被 `is_duplicate` 误合并的问题，现走 `link_versions` 只关联、不合并。
- enrich 接线：`enrichment/enrich.py` 已接入库流程（`ingestion/writer.py` 新建为真正写库器），缺字段补全一次、失败静默、`Paper.enriched_from` 可追踪；每批最多 8 次补全调用。
- OPML 分组持久化：新增 `StoredCollection` 模型（后端表 + iOS SwiftData），`GET /feeds/collections` 返回分组；重复导入按规范化 URL 去重，前后端统一用 URL 稳定 uuid5；iOS 顺带补了启动时从 SwiftData 恢复已存订阅（此前每次启动都从示例数据初始化）。
- PDF 后端流程：`ingestion/pdf_assets.py` 下载/缓存/元数据提取已验（arXiv 公开 PDF 2 篇，见 `Documentation/validation-pdf-backend.md`）；真机离线阅读仍留给用户。
- 清理：`AISummaryProvenanceLabel.Basis` 整个删掉（`fullText` 已无调用方），label 改为无参固定显示；Starlette 的 httpx TestClient deprecation 警告已消除——根因是 starlette 1.10 优先用 `httpx2` 包，`requirements.txt` 加 `httpx2>=2.0,<3`，不是屏蔽警告；`pytest.ini` 显式设 `asyncio_default_fixture_loop_scope`；全量测试 **178 passed、0 warnings**。
- iOS 云端可做部分：`Assets.xcassets` 已补（深墨蓝底 + 白色书签图标，18 张全尺寸）；Widget 已接 App Group 共享的今日日报，无数据时显示“暂无今日日报”，“尚未同步今日日报”文案全库清零。Swift 未编译，需用户在 Mac 上 Xcode 26 验证。

## 4b. 用户真机反馈（2026-11-30）后端已修

用户要求 App 完全空白交付：不要假数据、不要预设分类/检索。后端侧对应清理如下（测试见 `Backend/tests/test_blank_delivery.py`，新增 12 个；全量 **190 passed**，原 178 + 新增 12）。§2 未验证清单里没有与本项对应的条目（预设数据从未被列为“待验证”，而是直接修掉），故无项可移出；§1-4（`seed_demo.py --write` 入库 5 条）与 §1-5（`poll_tier1` 每小时轮询）两行描述仍成立，行为见下。

- 日报上下限：`DIGEST_SIZE = (8, 12)` 已删，改为单一内部常量 `DIGEST_MAX_PAPERS = 12`（`Backend/intelligence/digest.py`）。下限 8 从未在任何地方生效（旧代码只取了 `[:12]`），不是行为变更；上限没有任何用户入口与配置项（`api/config.py`、日报路由均无尺寸参数）。2 篇的库出 2 篇日报，不补到 8 篇；15 篇只取前 12 篇。
- 空库日报：`build_digest([])` 原先会写“今日无 Tier 1 重磅论文，以下为按相关度排序的最新论文。”（后面一篇没有），现明确写“今日暂无新论文。”，`paper_ids` 为空，不编论文；`generate_daily_digest` 空库仍持久化一行空日报（`paper_count` 0），`GET /digests/today` 可取、`papers` 为空。
- 预设定时轮询已清：`poll_tier1`（beat 每小时）原来轮询内置 `TIER1_JOURNALS` 前 8 名并经 Crossref 入库——新鲜安装无订阅也会被写库；现只轮询该用户自己启用的 `SubscriptionSource`，空库时不拉取、不写库。`TIER1_JOURNALS` 常量已从 `Backend/ingestion/scheduler.py` 删除。`poll_tier2` 原默认 EEG/BCI 验证查询（`VALIDATION_VERTICAL_QUERIES`），现无默认查询：不传查询即不拉取（验证切口仍是测试集，手动验证时显式传查询）。任务名 `poll_tier1` / `poll_tier2` 保留（仅表示轮询节奏），来源一律来自用户订阅或显式参数。
- `seed_demo.py` 默认仍是 dry-run（不传 `--write` 只打印、不写库）；`--write` 也不再写预设分类：5 个示例源 `category` 均为 NULL，分组只能由用户自建（`POST /feeds/collections`）或 OPML 导入产生。
- 新增删除接口（此前后端只有增查、没有删除）：`DELETE /subscriptions/{id}`（整数 `db_id` 或 UUID 字符串均可；iOS 侧只有 UUID），删订阅及所属来源，库内论文与用户分组不动；`POST /feeds/collections` 自建分组（按名幂等）；`DELETE /feeds/collections/{uuid}` 删分组、组内订阅去分组保留（`category` 清空），分组从 `GET /feeds/collections` 真正消失。OPML 导入顺带修了空分组不持久化的问题：现按解析出的全部分类建组，空分组也保留；二次导入去重不变。
- 复核确认无其他默认写库路径：`api/deps.py` 懒建表只建表、不写数据；`load_example_clusters()` 只在测试里调用，`classify()` 从不用它；`Uncategorized` 是未命中标记，不是预设分类；`ResearchInterest.min_relevance` 是用户自设的单条兴趣阈值，不是日报尺寸；Crossref 的 6–8 查询预算与 `max_enrich=8` 是内部限流/补全上限，不是用户可设的日报上下限。

## 4c. 用户真机反馈（2026-11-30）iOS 已修（只做静态检查，需用户在 Mac 上重新编译 + 真机复核）

用户在真机上装机后反馈：App 全是假数据、分类与检索不可自建、OPML 导入提示不支持、Library 点不进去。已按反馈逐项修完，用户 9 处 Xcode 修复已原样合并（见 iOS/README.md §验证状态）。

- Today：设置里的日报上下限已删（`dailyDigestSize` 字段、`Stepper` 8–12、相关 `@AppStorage` 键全清）；`SampleData` 全部清空（6 预设分类、10 预设订阅、10 篇假论文、3 预设关键词簇均为 `[]`）；`AppState` 出厂三数组全空，`hasRealData` 改为真实数据判断；`refreshToday()` 只拉真实订阅，无订阅直接返回、不编数据；无数据时 Today 显示空状态 + 指引去 Feeds 导入 OPML/添加订阅；示例横幅组件已删。
- Feeds：盾牌图标改为带文字的“检查订阅源”按钮（原来工具栏 `Label` 默认只显图标，用户看不懂），点后弹检查结果汇总；分类可新建/重命名/删除（删除时弹确认框选“订阅移到未分类”或“连同订阅一起删除”）；编辑模式加 `.onDelete` 删除订阅，滑动删除保留；删除/重命名/新建/暂停/排序全部写 SwiftData（`Store` 新增 `deleteSubscription` / `deleteCollection` / `renameCollection` / `updateSubscription` 等），重启不再复活；空分类也渲染（原来空分类 Section 不显示，新建的分类看不见也删不掉）；无订阅时空状态。
- OPML 导入（根因两点都已修）：(a) `UTType(filenameExtension: "opml")` 在 iOS 上返回 nil，旧代码 fallback 到 `.xml`，Files 里真正的 `.opml` 文件被置灰选不上；现导入用 `[.data]` + 回调手动校验 `.opml`/`.xml` 扩展名；(b) 回调直接 `Data(contentsOf: url)`，未对 security-scoped URL 取访问权，真机沙箱外读取直接失败；现先 `startAccessingSecurityScopedResource()`、`defer` 配对释放；错误提示已具体化（非 OPML 文件、读取失败、空文件、XML 解析失败、0 条订阅分别给中文原因）。导出 `fileExporter` 与 `OPMLDocument` 同样修过。
- 搜索：预设“常用检索”与写死“提示”已删（`KeywordClusterView` / `KeywordResultsView` 整个删掉）；改成用户自建/自删的“已保存的检索”，`@AppStorage("savedSearches")` 存 JSON 编码的 Data（@AppStorage 不支持数组，字符串数组存不住，用户 4 处 Xcode 修复之一已改成 Data + JSON，本轮保留未动）；保存成功后清空搜索框，列表立即可见；Section 加说明文案“你保存过的搜索词，点一下直接搜。”；无任何预设检索。
- Today（第二轮）：`TodayView` 出现时 `todayPapers` 为空即自动刷新（原来只挂在下拉刷新上），下拉走 `force: true`；`refreshToday(force:)` 加 5 分钟节流（非 force 且 5 分钟内已刷新过且已有论文时跳过，空时不节流）；后端拉取失败回退本地 RSS 直拉，不再直接 return；新增 `lastRefreshError`（中文），有订阅但拉空/失败时写清原因，Today 空状态有订阅时显示该原因、无订阅时显示原来的去 Feeds 指引；本地拉取跳过已暂停的订阅与无 feedURL 的追踪型订阅。
- Feeds（第二轮）：新建分类提示词删掉“例如‘脑机接口’”示例；每分类 Section 可折叠/展开（点分类行头部切换，chevron 展开朝下、折叠朝右），折叠状态用 @AppStorage Data + JSON 存 `Set<UUID>` 持久化，空分类也能折叠；订阅行改为 `NavigationLink` 进新建的 `SubscriptionDetailView`（已在 `project.pbxproj` 注册），详情页 `.task` 拉取该订阅、显示加载中/文章列表（标题/日期/摘要）、点文章经 `selectedPaper` 进 Reader、无 feedURL 显示“该订阅暂无 RSS 地址”、失败/空源显示中文原因、可刷新；`RSSClient.fetchFeed` 签名改为返回 `(papers:status:error:)`，错误原因中文区分 URL 无效/HTTP 状态码/解析失败/网络失败，调用方 `checkHealth`、`refreshToday`、详情页已同步改；OPML 导入成功与 AddFeed 添加成功后各立即触发一次 `refreshToday(force: true)`。
- Library：收藏、离线 PDF、标签、阅读历史四项全部改为 `NavigationLink` 入口行 + 数量角标，各进详情列表，列表里的论文点进 Reader（`appState.selectedPaper` → `ContentView` 的 `.sheet(item:)`，链路已核对）；阅读历史按时间倒序，解析不到 `Paper` 的条目只显示标题与日期、不可点。
- AddFeed：添加订阅后同时写 SwiftData（此前只改内存，重启会丢）；`FeedDetection.detect` 里对已清空的 `SampleData.keywordClusters` 的死循环已删。
- 已知未做（范围外）：无——原“订阅更新频率 `updateFrequency` 仍只改内存、`StoredSubscription` 无 `websiteURL` / `unreadCount` / `lastCheckedAt` 列”一项已于 2026-11-30 后端接线轮修掉（见 §4d）。

## 4d. 后端基础能力缺口已修（2026-11-30 接线轮，测试见 `Backend/tests/test_wiring_gaps.py`，新增 20 个；全量 **214 passed**，原 194 + 新增 20）

- 已读状态接线：`ReadingState` 表此前零引用，现已接线——`POST /papers/{id}/read`、`POST /papers/{id}/unread`（upsert，`{id}` 接受 DOI 或整数 db id，未知论文 404）、`POST /papers/read-all`（可带 `subscription_id` 只标该订阅）、`GET /papers/?read_status=all|read|unread`（无已读行即未读）、`GET /subscriptions/unread-counts`（分订阅未读数 + 含无源论文的总数）；`subscription_to_dict` 返回 `unreadCount`（由 `ReadingState` 算出）。`GET /papers/` 与 `GET /papers/{id}` 返回 `read` 布尔值。
- 按订阅取文章：选了 `GET /papers?subscription_id=…`（未另设 `GET /feeds/{id}/items`，只有一个论文列表面）。`subscription_id` 接受整数 `db_id`、稳定 UUID 或原始 feed URL / source_id 字符串；未知订阅 404。`Paper` 新增可选列 `source_id`（字符串，订阅源 id，如 feed URL；未改主键），入库时由 `poll_sources` 按订阅源逐条打标（`RawItem.extra["source_id"]` → `normalize` → `store_paper`），`ingest_items` 也接受 `source_id` 参数。
- `FeedItem` 死表已删：`Backend/models.py` 里的 `FeedItem` 模型整段删除，全库 grep 确认零引用（无 Python、无 SQL、无 iOS 引用），`feed_items` 表不再建表。`Documentation/architecture.md` 第 53 行的提及已由协调人同步改掉。
- 订阅字段持久化：`Subscription` 新增 `website_url`、`update_frequency`（默认 `daily`）、`last_checked_at` 三列；`subscription_to_dict` 返回 `websiteURL`、`updateFrequency`、`lastCheckedAt`、`unreadCount`（另有 snake_case 别名）。OPML 导入把 `htmlUrl` 存进 `websiteURL`，导出写回真实值。`lastCheckedAt` 由 `poll_tier1` 轮询后更新。`updateFrequency` 存小写 slug（`hourly` / `daily` / `alternate_days` / `weekly` / `manual`），与 iOS `UpdateFrequency` 的首字母大写 raw value（`"Daily"` 等）拼写不同，iOS 侧解码映射留给 iOS 组。
- 订阅修改接口：新增 `PATCH /subscriptions/{id}`（改名、改分类、改 `websiteURL`、改频率、启用/暂停；分类改的是该订阅全部来源行的 `category`，因 `Subscription` 本身无分类列；非法频率 400，未知订阅 404）。`POST /subscriptions/` 接受 `feedURL` 参数并同时建 `SubscriptionSource` 行（此前只建 `Subscription` 行、挂不上 feed URL），另接受 `websiteURL` / `updateFrequency`。
- 健康检查定时：celery beat 新增 `feed-health-6h`（每 6 小时跑 `scheduler.tasks.check_all_feed_health`，逐个检查用户已启用的订阅源，结果写 `FeedHealth`），已有 `daily-digest-0830` 与 `poll-tier1-hourly` 两项未动；新增手动触发端点 `POST /health/feeds/check`（同步跑同一任务，无订阅时 `checked` 为 0）。
- 标题相似度去重接线：`deduplication/dedup.py` 的 `title_similarity` / `is_duplicate` / `link_versions` 已接进 `ingestion/writer.py` 的 `store_paper`（DOI 精确去重之后）：改写型重复按已有行返回、不重复入库；预印本/正式版配对各存一行并双向写 `PaperVersion` 关联、绝不合并；DOI 不同的两篇即使标题相似也不合并（已有防护分支保留）。扫描池为最近入库的 2000 篇（2026-11-30 D 组由 500 扩大，环境变量 `DEDUP_SCAN_POOL` 可配，见 §4e），超池旧文仍由 DOI 去重兜底。
- 日报窗口外回退已删：`generate_daily_digest` 窗口内无新文时出空日报（body 明确写“今日暂无新论文”，`paper_count` 0），不再拿库里旧文填充冒充今日日报。
- `digests.py` 里“日报任务仍未接线”的过期 docstring 已改掉（任务自 A 组起就是接线的）；`poll_tier1` / `poll_tier2` 的 enrich `mailto` 现从环境变量 `SCHOLARFEED_CONTACT_EMAIL`（优先）或旧的 `CROSSREF_MAILTO` 取，两者都空时传空串走匿名池，不编造邮箱。`Infrastructure/.env.example` 已由协调人补上 `SCHOLARFEED_CONTACT_EMAIL` 一行。

## 4e. D 组已修（2026-11-30，后台刷新 + 字体/外观 + 去重池 + 迁移安全）

iOS 只做静态检查（括号平衡 + 引用核对；本机无 Xcode，未编译），需用户在 Mac 上重新编译 + 真机复核；后端测试见 `Backend/tests/test_dedup_pool.py`，新增 6 个。独立检查轮（2026-11-30，见 §4f）重跑：`test_sync.py` 12 个全过，全量 **273 passed**，此前这里写的“269 passed + 1 failed（`test_resurrect_needs_edit_newer_than_tombstone`）”已过期——该失败在并行组合并后已不存在。

- iOS 后台刷新（BGTask）：`iOS/App/ScholarFeedApp.swift` 注册 `BGAppRefreshTask`（identifier `com.abwoo.scholarfeed.refresh`），`iOS/Resources/Info.plist` 配 `UIBackgroundModes` 的 `fetch` 与 `BGTaskSchedulerPermittedIdentifiers`（同一 identifier）。行为：每次任务先预约下一轮（最早 1 小时后，实际执行时间由系统按电量/使用习惯/联网决定，1 小时只是请求、不是保证）；任务只在有网时跑（`NWPathMonitor` 一次性判断，不发探测请求），无订阅时直接完成、不拉取、不编数据；拉取复用 `AppState.refreshToday()` 的正常规则（手动更新频率的订阅在自动刷新时跳过、后端优先失败回退本地 RSS、只有真正新增的论文才计未读；5 分钟节流也在函数里，但后台用的是全新 AppState，`lastRefreshDate` 未持久化、每次都是 nil，所以节流在后台实例上基本不触发，后台刷新不会因此被跳过）；失败不扰民——不弹错误、不发通知、不改角标，原因只写进内存的 `lastRefreshError`，用户下次打开 Today 的空状态里才看到；任务恰好完成一次（过期与正常完成竞态由锁保护的 `BackgroundTaskCompletion` 保证）。§7b 的“iOS 后台刷新未加”一项已移出。仍不是实时的：系统可能数小时不派任务，后端 Celery beat 仍是日报的主力，BGTask 只是 iOS 端的补充。
- 字体/夜间模式应用内控制：新建 `iOS/Features/Settings/AppearanceSettingsView.swift`（字体小/标准/大三档，外观跟随系统/浅色/深色三档，改完立即生效，`@AppStorage` 持久化，键 `scholarfeed.fontSize` / `scholarfeed.appearance`，另有预览区与恢复默认按钮）；`ScholarFeedApp.swift` 在场景根应用 `.preferredColorScheme` 与 `.dynamicTypeSize`（小→`.medium`、标准→`.large`、大→`.xLarge`；标准即系统默认）。字号是系统动态字号基础上的相对缩放（小 0.85、标准 1.0、大 1.15），不替代系统的无障碍大字号。`SettingsView.swift` 本组未改（协调人统一合并）：在其中加以下 3 行即接入入口——
  ```swift
  Section("外观") {
      NavigationLink("字体与外观") { AppearanceSettingsView() }
  }
  ```
  §7b 的“字体/夜间模式无应用内控制”一项已移出。选项枚举与键定义在 `iOS/Core/AppearanceOptions.swift`（纯 Foundation，可进测试包），`iOS/Tests/AppearanceOptionsTests.swift` 新增 9 个测试（字号倍率顺序、标准为 1.0、外观映射、键名钉死等）。
- 标题相似度去重扫描池：默认由 500 扩大到 2000（`Backend/deduplication/dedup.py` 的 `DEFAULT_DEDUP_SCAN_POOL`），`ingestion/writer.py` 的 `_find_title_match` 改读 `dedup_scan_pool()`；部署方不用改代码，设环境变量即可配，如 `DEDUP_SCAN_POOL=5000`，非法值（非数字、≤ 0）回落默认、不 crash 入库。`Backend/api/config.py` 未动（别组文件），环境变量直接在去重模块读。DOI / PMID / arXiv ID 精确去重是独立的无界数据库查询，不受池限制，超池旧文仍由它兜底。诚实局限（未修、不要假装全覆盖）：无任何标识符的改写型重复一旦旧过池子仍会漏网存成第二行，调大池子只移动边界；`test_dedup_pool.py` 有一个测试专门把这一漏网行为钉死（池子为 3 时，池外改写重复入库为新行），防止将来有人误以为已全覆盖。§7b 的“扫描池上限最近 500 篇”一项已移出。
- SwiftData 新列轻量迁移安全：`ScholarFeedApp.swift` 不再用 `.modelContainer(for:)` 隐式建库，改为迁移安全工厂 `makeModelContainer()`：启动时先备份（`default.store` 及 `-shm` / `-wal` 存在即拷进 `Application Support/ScholarFeedStoreBackups/ScholarFeedStoreBackup-<UTC 时间戳>/`，同秒二次备份加 `-2`、`-3` 后缀、永不覆盖旧备份），再尝试打开（轻量迁移在此步发生），失败时不删库、不静默清空——原库文件原样留在磁盘，本次启动用内存容器打开（订阅与收藏不显示），并弹中文提示说明旧数据已保留、重启会再次尝试升级、请勿卸载 App（卸载会删掉旧库）。备份是尽力而为（拷失败不阻塞启动）；`try!` 只用于内存容器（无 I/O、实践中不会失败）。§7b 的迁移相关条目改为：保护逻辑已入代码，但仍需真机冷启动确认（步骤见下）。
- 迁移回归测试：能加的已加——`iOS/Tests/AppearanceOptionsTests.swift` 的 `StoreBackupTests`（3 个）覆盖备份命名规则（固定前缀、UTC 时间戳格式、不同秒名字不同、三个 store 文件全在列），这是“二次备份永不覆盖首次”这一条绝不能回归的规则。不能加的：真正的 ModelContainer 迁移测试加不进 `ScholarFeedTests.swift`——该测试包只编译 `Core/`（见 `iOS/project.yml`），`Stored*` 模型与 `ScholarFeedApp` 都在 app target 里，测试包里没有它们；要测真实迁移需在 Mac 上另建 host-app 测试 target（改 `project.yml`），超出本轮静态检查范围。真机冷启动确认步骤（用户在 Mac 上做）：1. 先装旧版 App（装有 2026-11-30 日常审计轮之前的数据，即 `StoredSubscription` 只有 5 列之前的库），导入一个 OPML、标几篇已读、确认订阅与未读数都在；2. 不卸载，直接覆盖安装新版；3. 冷启动一次，确认订阅/分类/未读数/收藏/已读状态全在、未丢库；4. 再查 `Application Support/ScholarFeedStoreBackups/` 下多了一个时间戳备份目录；5. 若启动弹“数据库升级失败”，不要卸载、不要删 App，按提示重启一次再看，旧库仍在原位。

## 4f. 独立检查轮已修（2026-11-30，全新一组复查 A/B/C/D，逐项读代码 + 跑测试）

- 后端插件“断开”不断开（真 bug，已修）：`Backend/plugins/store.py` 的 `set_key()` 把粘贴的 Key 镜像进 `os.environ` 供适配器读取，但 `clear_key()` 只删 `_KEY_STORE`、不动镜像，`has_key()` 仍从环境变量读到 Key，`POST /plugins/{id}/disconnect` 后卡片仍显示“已连接”、适配器仍能拿到 Key。复现：无部署方环境变量时粘贴 Key → 断开 → `GET /plugins/exa` 仍 `connected: true`，`EXA_API_KEY` 仍在 `os.environ` 里。根因是断开时分不清“部署方设的变量”和“粘贴镜像的变量”。修法：`set_key()` 记录镜像前原值（`_MIRRORED_ENV`，无原值记 None），`clear_key()` 按记录恢复（有原值恢复原值、无原值删变量），`remove_plugin()` 与 `reset_plugin_store()` 同样清理镜像。`Backend/tests/test_plugins.py` 新增 2 个回归测试：无部署方变量时粘贴→断开→真正未连接且环境变量已清；覆盖部署方 Key 后断开恢复部署方原值（不断部署方的连接）。此前已有的 `test_disconnect_forgets_pasted_key` 没覆盖这条路径（它先设了部署方变量、断开后仍连通是预期行为，又直接调 `store.clear_key` 而非走端点），所以 bug 漏网。
- `iOS/project.yml` 与已提交 `project.pbxproj` 漂移（真问题，已修）：Tests target 在 project.yml 里整包编 `Core/`、无任何排除，而 pbxproj 的 Tests Sources 阶段只编其中 9 个文件，刻意排除了 `AIConfig.swift` / `AIClient.swift` / `PluginRegistry.swift`。`AIConfig.swift` 引用 `KeychainHelper`（在 Persistence，不在 Tests target 里），`AIClient.swift` 依赖它——下次 `xcodegen generate` 会把两者加进测试包，测试包编译失败。修法：project.yml 的 Tests target 加 excludes（上述三文件）；Widgets 与 ShareExtension 的 excludes 也补上 `PluginRegistry.swift`，与 pbxproj 一致（扩展从不用插件，且 `Plugins.json` 不在扩展包内）。本机无 Xcode、未装 xcodegen，未能实际跑一次生成验证，只核对了 YAML 可解析与排除列表。
- `Infrastructure/.env.example` 缺插件 Key 占位（小缺口，已修）：文档要求部署方用环境变量设 `EXA_API_KEY` / `ZOTERO_API_KEY`，但 `.env.example` 只列了其他 Key，未列这两项。补空占位行（无真实值）+ `ZOTERO_USER_ID`。
- 文档过期项已同步修正：§7b 的“订阅库未实时同步（iOS 没有调用方）”与“返回滚动位置无显式保持代码”两条已移出本节——同步已有完整调用链（`POST /subscriptions/sync`，`AppState.syncSubscriptionsIfConfigured` 启动与每次刷新时跑，`Store.pushLocalChanges` / `pullRemoteChanges` / `syncSubscriptions`，`APIClient.syncSubscriptions`；见 `Documentation/sync.md`），滚动恢复已有显式代码（Today 与订阅详情页用 `lastOpenedPaperID` + `ScrollViewReader.scrollTo`，读完返回回到刚打开的那篇）。诚实范围：同步是启动/刷新时拉取合并，不是实时推送；同一 feed 在两端各建一份时不按 URL 合并（见 sync.md §7）；Library / Search / Feeds 列表仍靠 SwiftUI 默认保留，未加显式恢复。

## 4g. Reader 真机反馈轮已修（2026-11-30，只做静态检查，需用户在 Mac 上重新编译 + 真机复核）

用户在真机上试过新版：点进 Reader 有东西了，但一堆操作没反应。逐项先读代码找的根因：

- 一直转：摘要加载（`loadSummary`）直接 `await` 后端请求，`APIClient.get` 用 `URLSession.shared`、请求上没设超时，挂起时只有无限转圈，无失败态、无重试；`.task` 无 id，视图重建可能重跑。修法：新 `withTimeout`（`ReaderComponents.swift`，任务组竞速）包住摘要（20 秒）、下载（60 秒）、PDF（30 秒）；摘要改 `SummaryState` 状态机（idle/loading/loaded/failed），失败给中文原因 + 重试按钮；`.task(id: paper.id)` 每篇只触发一次；摘要/AI 解读/PDF/下载加载态分开，一个卡住不拖垮整页。另：`PDFKitView` 原先在主线程同步 `PDFDocument(url:)` 拉远程 PDF，网络一慢整页卡死，链接失效时只剩空白页；现 `PDFReaderSheet` 先经 `URLSession` 下载（超时 + HTTP 状态检查）再 `PDFDocument(data:)`，加载中显示进度、失败显示中文原因 + 重试。
- 标题/摘要没封装：原先标题/作者/日期/期刊是 `ReaderView.header` 内联 VStack，缺字段直接少一行（无作者、无期刊、无日期时留白乱），缺摘要时整个 section 不渲染，分不清“没有摘要”还是“没加载出来”。修法：拆成 `PaperHeaderView` / `PaperMetaView` / `AbstractView`（`ReaderComponents.swift`），兜底为“标题未知”“作者未知”“期刊未知”“日期未知”“暂无摘要”，长文本强制多行换行不截断，标题与摘要支持系统选中（`.textSelection(.enabled)`）。
- ••• 菜单没反应：Reader 原先根本没有 ••• 菜单，三个操作是正文下方的内联按钮，且各有静默失败路径——下载无 PDF 时 `guard` 失败直接 `return`；PDF 的 sheet 在 URL 为空时是空白页；Safari 的 sheet 同理；DOI 含非法字符时 `URL(string:)` 返回 nil 静默跌回。修法：工具栏加真的 `ellipsis.circle` 菜单（离线下载/阅读 PDF/打开原文/删除已下载），每个操作先校验再执行（无 PDF、无原文链接、链接无效都弹中文原因）；DOI 先做路径百分号编码；下载有“正在下载 PDF…”进度，成功/失败都弹提示；两个 sheet 再也不许是空白页（无 URL 时显示中文原因）。三个操作仍保留在原内联区的是分享/导出 BibTeX/RIS 与 Zotero 说明，不再重复放下载/PDF/原文按钮。
- 高亮与笔记乱：摘录只能手打（正文不可选中，选中建高亮的流程不存在）、笔记只能建不能改不能删、保存用 `try?` 静默吞错；`PaperNote` 模型在 `Models.swift` 里存在，但无任何 UI 与 Store 引用，整篇笔记功能根本不存在。修法：拆成 `HighlightRowView`（摘录与笔记分开展示、可编辑、可删除）/ `HighlightEditorView`（`TextEditor` 正常输入换行、占位文案、剪贴板粘贴入口——SwiftUI 读不到 Text 的选中文本，剪贴板是选中后建高亮的真实桥梁）/ `PaperNoteEditorView`；补 `StoredPaperNote`（`paperID` 唯一，一篇一条笔记）+ `Store.savePaperNote` / `deletePaperNote` / `fetchPaperNote` 与 `updateHighlight` / `deleteHighlight`，并注册进 `ScholarFeedApp` 的 Schema（轻量迁移，新表）；保存失败给中文原因。高亮仍走 SwiftData（`StoredHighlight`），重启后还在。
- 回归测试：`Backend/tests/test_reader_static.py` 新增 9 个（括号平衡、超时/失败态/重试、组件与兜底、••• 菜单与校验文案、高亮笔记组件与编辑删除、笔记持久化、引用核对、禁令 grep）。全量 `./run_tests.sh` **282 passed**（原 273 + 新增 9），iOS 只做静态检查，未在本机编译（本机无 Xcode）。仍需用户真机复核：点文章进 Reader 看转圈与标题摘要 → 点 ••• 逐个试离线下载/阅读 PDF/打开原文 → 选中一段文字做高亮、写笔记、重启后检查还在不在（见 §1 第 2 行）。

## 4h. 插件找不到 + 清小字 + 选中即高亮（2026-11-30，只做静态检查，需用户在 Mac 上重新编译 + 真机复核）

用户在真机上找过：插件入口找不到，列表里也没有 Exa 等三个，跟没做一样。逐项核实，四个根因全部属实：

- (a) 入口埋在设置页第 4 个 Section 里，行上只写“插件”两个字、无数量、无状态，滑过去就错过；设置页标题还是英文 "Settings"。修法：插件行提到设置页顶部第一个 Section，带数量角标（如“3 个插件”，从列表回设置时重读），标题改成中文“设置”。
- (b) 清单加载静默失败：`PluginRegistry.loadCatalogue()` 用 `Bundle.main.url` 找 `Plugins.json`，找不到或解析失败就返回 `[]`，列表只显示“暂无插件”，用户分不清是没做还是加载失败。修法：代码里内置三条插件记录作 fallback（与 `Plugins.json` 内容一致：Exa / Obsidian / Zotero），加载失败时显示这三条，并在列表里明确显示一句错误原因；`loadCatalogue()` 改成返回 `(plugins, error)`。
- (c) `refreshFromBackend()` 破坏性合并：后端列表整体替换本地列表（自定义插件除外），后端一出问题或返回空列表就可能把本地列表冲掉；本地已删的插件也会被后端复活。修法：抽成 `mergeBackendPlugins()`——后端只许合 enabled / connected 状态、加本机没见过的行，永不删本地插件、永不把本地列表替换成空、永不复活本地已删的插件；空后端列表只记一条原因，本地原样不动。
- (d) 后端插件状态只存进程内存（`Backend/plugins/store.py` 开头已写明），重启后端恢复成三个插件全部关闭、无 Key。修法：新建 `plugin_records` 表（`Backend/models.py` 的 `PluginRecord`，`create_all` 覆盖），安装 / 启用 / 关闭 / 删除 / 自定义插件 / 非敏感 config 全部写表，重启后从表里恢复；Key 仍然只存环境变量 / 进程内存，表里没有 Key 列。`reset_plugin_store()` 改成清表 + 重建；“删光全部插件后重载仍为空”与“空表首次启动才播种”都钉了测试（按表是否新建判断，不按行数判断）。

iOS 端状态已核实：删除 / 开关 / 断开走 UserDefaults overrides（`PluginRegistry`），新开一个实例（模拟重启）后状态还在，有 XCTest 覆盖。另：界面上不再写“内置插件”四个字——“插件清单”“全部插件已安装”，就当先提供了 3 个，用户可不用、可删除。

小字清理：全库 `.font(.caption)` 93 处逐项过完，删 11 处、其余 82 处留。删的是解释性 / 开发者口吻 / 重复说明：设置页 AI 解读与关于的 footer、订阅来源整 Section、插件列表顶部长说明与自定义 footer、外观两处 footer 与预览说明、AI 设置两处说明、订阅编辑的 id 说明、搜索页已保存检索 footer、Reader 里抽取式摘要说明、“未拿到全文写未核实”说明、Zotero 跳转绕弯说明、付费墙说明；其余全部缩成一句最短的必要提示。留的是数据性小字（来源、日期、作者、状态徽标、未读数、上次检查时间）与必要的失败原因、空状态指引、操作反馈。被删文案在代码里无残留（`Backend/tests/test_plugin_fix_static.py` grep 钉死）。

选中即高亮（用户 2026-11-30 已定，取代复制粘贴桥梁）：摘要改走 UITextView 桥接（新文件 `iOS/Features/Reader/HighlightTextView.swift`，`UIViewRepresentable`）：长按选中一段文字，系统菜单里点“高亮”就直接存成高亮（paperID + 选中文本 + UTF-16 偏移量，存 `Highlight` / `StoredHighlight` 新加的 `rangeLocation` / `rangeLength` 可选列，轻量迁移加列，旧行无偏移量时按文本搜索定位），文本里即时渲染黄色底色；点已有高亮打开编辑器看摘录、写笔记、删除。复制粘贴编辑器留作备用，但 UI 不再教用户走旧路。范围：摘要 only——翻译仍是 SwiftUI Text，全文在 PDF 阅读器里、不是可选中文本，Reader 里没有别的正文可桥接。

再检查另查出并修掉的问题：`iOS/Features/Reader/ReaderComponents.swift` 是磁盘上有、pbxproj 里没有的唯一 Swift 文件（f8f703a 轮新增时漏注册），本轮已注册进 pbxproj；同时 `PluginRegistry.swift` 补进 Tests target（`project.yml` 的 Tests excludes 删掉这一项，`iOS/Tests/PluginRegistryTests.swift` 新增 8 个 XCTest 覆盖 fallback、非破坏合并与 overrides 重启还在）——§4f 里“Tests target 排除 PluginRegistry.swift”那句已过期，以本节为准。另：`§4g` 里“剪贴板是选中后建高亮的真实桥梁”那句已过期，以本节的桥接为准。

回归测试：`Backend/tests/test_plugin_fix_static.py` 新增 10 个（入口可达、无“内置插件”文案、fallback、非破坏合并、后端持久化、已删小字无残留、必要小字还在、桥接接线、pbxproj 注册、括号平衡）；`Backend/tests/test_plugins.py` 新增 5 个（重启后状态恢复、删除持久化、reset 清表重建、Key 永不进表、删光后仍为空）；`Backend/tests/test_db_init.py` 加 `plugin_records` 建表断言。全量 `./run_tests.sh` **297 passed**（原 282 + 新增 15），iOS 只做静态检查，未在本机编译（本机无 Xcode）。真机复核见 §1 第 2 行；桥接另有两个编译风险点需在 Mac 上先看：`Coordinator` 标了 `@MainActor`（若报隔离错误，摘掉该标注即可）、`buildMenu(with:)` 的“高亮”菜单项是否随选中出现。

## 7. 日常 RSS 对照审计（2026-11-30，4 组并行只读审计 + 4 组并行修复）

对照标准：Reeder / NetNewsWire / Feedly / Inoreader 的基础能力，只比必须有的部分，不比花哨功能。审计结论逐项核实自代码（文件:行号），不是凭印象。

### 7a. 审计出的缺口，全部已修（iOS 只做静态检查，未编译；后端测试 214 passed）

| 审计项 | 修了什么 |
|---|---|
| 订阅无法编辑 | 详情页加编辑入口：改名、改 URL、改分类；换 URL 不换 id，保存后立即重拉验证 |
| 网站 URL 不能自动发现 feed | `FeedDiscovery`：先当 feed 拉，失败解析首页 `<link rel="alternate">`，再试 `/feed`、`/rss`、`/rss.xml`、`/atom.xml`，逐个真拉验证 |
| 加订阅不验证、DOI/期刊/关键词建成死订阅 | 加之前先拉一次，拉不到报错不建；DOI/期刊/关键词分支不再建无 feedURL 的订阅，明确提示暂无 RSS |
| Feeds 页无刷新入口、未分组/分类不能排序 | 工具栏加“全部刷新”+ List 下拉刷新；未分组加 `.onMove`；分类加拖动排序 + 上移/下移菜单，排序经 `Store.saveCollectionOrder` 持久化 |
| 失败提示只在空状态可见 | Today 非空时部分源失败在列表顶部显示失败横幅（哪个源、什么原因，可关闭）；行内显示上次检查时间 |
| 未读系统整条链路缺失 | 刷新时新增论文按订阅累加 `unreadCount`；点开标已读递减；`markAllRead()` 全部已读；`totalUnread` 总数；订阅详情页拉取也计入未读（`ingestDetailPapers`） |
| `StoredSubscription` 缺 5 列 | 补 `unreadCount / lastCheckedAt / websiteURL / updateFrequency / lastError`，全部带默认值（轻量迁移），`updateSubscription` 写全量；后端 `Subscription` 同样补 `website_url / update_frequency / last_checked_at` |
| 收藏/历史/下载/今日只存内存，重启即丢 | 收藏与已读走 SwiftData（`StoredPaper.isSaved/isRead`，`upsertPapers` 已启用）；阅读历史与下载索引走 UserDefaults JSON；今日论文走 `StoredPaper.cachedAt` 缓存（24 小时内），冷启动先显缓存再后台刷新；下载索引启动时与 Documents 目录核对重建 |
| 列表行缺摘要与来源、分享缺文章本身 | `PaperRowView` 加摘要（2 行）与来源名；Reader 加分享文章的 `ShareLink`（DOI 优先，无 DOI 用 pdfUrl） |
| 无应用内网页浏览 | 新增最小 `SafariView`（SFSafariViewController 封装），“打开原文”默认应用内打开，保留“在 Safari 中打开” |
| 搜索语料过窄、无筛选排序 | 语料扩宽到今日+收藏+历史；加按订阅/分类筛选与排序切换（相关度/日期倒序/日期正序） |
| 标签只有派生统计 | 自定义标签：单篇打标签/去标签、标签重命名/删除（只删标签不删论文），复用 `Paper.keywords`，无新模型字段 |
| 图片显示缺失 | RSSClient 解析 enclosure / media:content / media:thumbnail / Atom 图片 enclosure / JSON Feed `image`，填 `Paper.imageURL`；列表 64×64、Reader 头部大图，`AsyncImage` 仅成功态渲染 |
| Library 空状态弱 | 收藏/离线/标签/历史四处改成 `ContentUnavailableView` + 可点下一步按钮 |
| 后端已读表空转 | `ReadingState` 接线：`POST /papers/{id}/read|unread`、`POST /papers/read-all`、`GET /papers/?read_status=`、`GET /subscriptions/unread-counts` |
| 按订阅取文章无端点 | 选了 `GET /papers?subscription_id=…`（整数 db_id、UUID、feed URL 均可）；`Paper` 加可选列 `source_id`，入库时按订阅源打标 |
| 订阅新建/修改 API 不完整 | `POST /subscriptions/` 接受 `feedURL` 并同时建源行；新增 `PATCH /subscriptions/{id}`（改名/改分类/改 websiteURL/改频率/启用暂停） |
| 健康检查无定时 | beat 加 `feed-health-6h`（每 6 小时）+ 手动触发 `POST /health/feeds/check`；`SCHOLARFEED_CONTACT_EMAIL` 已补进 `Infrastructure/.env.example` |
| 标题相似度去重未接线 | 已接进 `ingestion/writer.py` 的 `store_paper`（DOI 精确去重之后），改写型重复不入库、预印本/正式版只关联不合并 |
| 日报拿旧文填充 | 窗口内无新文出空日报并明确写“今日暂无新论文”，不再拿旧文冒充 |
| `FeedItem` 死表 | 已删（全库零引用）；`Documentation/architecture.md` 第 53 行的提及已同步改掉 |
| `updateFrequency` 大小写 | 后端存小写 slug，iOS 新增 `UpdateFrequency.fromBackend(_:)` 大小写兼容映射 |
| `Collection.isExpanded` 死字段 | 已删，折叠状态统一走 FeedsView 的 `@AppStorage("collapsedCollectionIDs")` 唯一一轨 |

### 7b. 审计后仍未修（诚实列出）

- （已从本节移出，见 §4f：订阅同步已有完整调用链——同步是启动/刷新时拉取合并，不是实时推送；返回滚动位置在 Today 与订阅详情页已有显式恢复代码。）
- （已从本节移出，见 §4e：字体/夜间模式应用内控制、标题相似度去重扫描池上限、iOS 后台刷新 BGTask——三项均已修。）
- 本轮所有 iOS 改动只做静态检查（括号平衡 + 引用核对），需用户在 Mac 上重新编译 + 真机复核；SwiftData 轻量迁移的保护逻辑已入代码（先备份、失败保留旧库、内存容器 + 提示，见 §4e），但仍需在装有旧版数据的真机/模拟器上按 §4e 的冷启动步骤确认一次不丢库。

## 5. 抽测中发现的真实问题

- `rss.arxiv.org/rss/physics.med-ph` 与 `rss.arxiv.org/rss/q-bio.NC`：HTTP 200 但解析出 0 项，`check_feed` 判为 `empty`（2026-11-30 抽测）。可能原因：该分类近期无新内容，或 `rss.arxiv.org` 对该路径返回空 feed；需后续复查，不宜直接判为失效源。
- 全量订阅源普查（2026-11-30，见 `Documentation/source-census.md`）：34 个可实测源，ok 19、empty 6（全部是 arXiv RSS，第四轮连续复现）、rate_limited 5、error 4。新增状态：bioRxiv RSS 本次 429（60 秒后重试仍 429，本机共享 IP 限流，API 正常，不代表源已死）；Europe PMC REST 两次 30 秒读超时（此前三轮均为 ok，需换出口网络复测）；OpenAlex / Semantic Scholar 仍是 429（共享 IP 匿名配额耗尽）。
- 已失效的订阅地址（DEPRECATED，2026-11-30 复测）：`nature.com/nneuro.rss`（303 跳转到登录页、跟随后 404；本次普查直接 404）；替代地址 `nature.com/subjects/neuroscience.rss`（30 项，ok）与 `nature.com/neuro.rss`（8 项，ok）可用。新增 DEPRECATED（均为经济轮猜测地址、404、未找到可用替代，不编造）：RePEc NEP `ideas.repec.org/n/nep-all.rss`、Oxford QJE `academic.oup.com/rss/site_5311/3103.xml`。Europe PMC search RSS（`europepmc.org/searchrss`）本机云端 IP 被 Cloudflare 403 拦，REST API 仍是支持的路径，403 不代表源已死。

## 6. 全局禁令遵守情况

- 未编造任何论文、DOI、API Key（测试用的 `10.1234/test.5678` 仅存在于测试代码与一行路由注释的示例中，不在业务逻辑里）。
- 未爬 Google Scholar；未绕付费墙；PDF 只接受开放获取来源（`PDFAsset.source` 字段注明）。
- Scopus / WoS / CNKI 未验证处均已在本文、`ACCEPTANCE.md`、`Documentation/mail-to-feed.md` 中写清。
- 本轮推库前已 grep 核查：无个人订阅清单、关键词清单或 OPML 数据进库；`abwoo` 只出现在 GitHub 组织名与 Bundle ID 前缀（`com.abwoo.scholarfeed`，自 0.1.0 起即是公开标识）。

## 7c. 第一档能力（全文 + AI 深讲接全文 + 问答 + 图表，2026-11-30）

- 已做完（代码与测试，未提交、未推送——风险扫查轮正在同一棵树上改动，待其推完同步后再推本轮）：全文管线（优先级与缓存见 `Documentation/fulltext.md`）、Exa 两个真实调用点（全文兜底 + `POST /plugins/exa/search`）、AI 深讲接全文、就这篇问答、图表单独看。全量 `./run_tests.sh` **348 passed**。
- 开放 PDF 提文字当前休眠（无 pypdf/pdfminer 等库），PDF 正文走 Exa contents 兜底；无 Exa Key 且论文只有 PDF 时，全文仍只有摘要。
- iOS 只做静态检查，未编译；Reader 里三个新文件（ReaderFullText/ReaderQA/ReaderFigures）已注册进 pbxproj 的 app target，需 Mac 上编译验证（特别是 `HighlightableAbstractView` 复用于全文、`fullScreenCover(item:)`、`navigationDestination` 三处）。

## 7d. 第二档 + 第三档能力（引用链 + 跨篇对比 + Zotero 双向 + Obsidian 导出 + 稍后读 + 阅读进度，2026-11-30；多设备同步不做）

- 已做完并已推送（与本节同批）：引用链（Crossref + OpenAlex，429 退避、失败明示）、跨篇对比（五列表、逐格 quote 校验）、Zotero 双向（拉回/推送/冲突最新者胜）、Obsidian 导出（Markdown + obsidian://new）、稍后读队列（SwiftData 持久化，与收藏互不干扰）、阅读进度与预计时间（中文 400 字/分钟、英文 200 词/分钟估算，进度只存本地）。全量 `./run_tests.sh` **424 passed**（358 + 新增 66，全部 mock 网络）。iOS 只做静态检查（50 个 Swift 文件括号平衡，剥离字符串/注释/多行字符串后计数），未在本机编译；7 个新 Swift 文件已注册进 pbxproj 的 app target，project.yml 用目录 glob，regenerate 时自动拾取。
- 诚实局限：OpenAlex 在共享 IP 上曾 429，只能优雅降级、不能保证该源可用；Crossref 引用质量取决于出版社是否 deposit 结构化 reference，只有 unstructured 文本的条目原样保留；对比与引用缓存后端是进程内存、重启即失（iOS 侧 UserDefaults 缓存 7 天可顶一层）；Zotero 拉回条目只有年份、publishedAt 留空，本地论文无编辑时间戳、本地改过笔记/高亮可能漏判冲突；阅读进度恢复是 5 个离散锚点的“附近”，不是精确到行，且一次会话内只增不减；多设备同步用户明确不做，队列与进度只存本机。
- 仍需用户在真机上复核：引用链点进一篇顺着找下去；选三篇做对比；配 Zotero Key 拉回再推回；导出一篇笔记到 Obsidian；加一篇稍后读、重启后还在；打开一篇长文看预计时间与进度续读；编译时重点看 7 个新文件的 target 注册、`navigationDestination(item:)` 推 ReaderView、`ZoteroSyncItem` 的自定义 `init(from:)` 与合成 `encode(to:)`、`ScrollViewReader` 包裹后的布局。

## 7e. 细节打磨轮（2026-11-30；五组并行 + 独立整合收尾）

- 已做完并已推送（与本节同批）：后端中文错误表 + 全局 500/400 处理器；Retry-After 60 秒封顶四处统一复用 `adapters/base.py`；订阅 URL 密码剥离（入库 + 读出双轨）；AI 解读/问答成功结果内存缓存 7 天；iOS 用户可见错误全中文（`UserFacingErrors` / `DOIURL` / `SafeURL`）、删除确认框、搜索防抖、导航标题全中文、日期统一 `SFDateFormatting`；Apple Intelligence 三原因诊断 + 设置页状态行与“重新检查” + Reader 兜底按钮。全量 `./run_tests.sh` **459 passed、0 failed**（424 + 细节轮新增 35，见 `ACCEPTANCE.md` 细节轮一节）。iOS 只做静态检查（54 个 Swift 文件括号平衡，剥离字符串/注释/多行字符串后计数），未在本机编译；4 个新 Swift 文件已注册进 pbxproj（`UserFacingErrors.swift`、`OnDeviceAvailability.swift` 进 app + Tests target，`SFDateFormatting.swift` 只进 app target，`OnDeviceAvailabilityTests.swift` 只进 Tests target；Widget/Share 扩展未引用这三份 helper，按规则不编进扩展）。
- 诚实局限：AI 解读/问答/对比/引用四处缓存都是后端进程内存、重启即失（iOS 侧 UserDefaults 缓存 7 天可顶一层）；Apple Intelligence 诊断只能分清三种系统原因，系统侧“模型没交给第三方 App 用”的状态无法从 App 内验证，需真机看状态行；预计时间仍是 400 字/200 词的公开估算口径，不是实测值；日期统一只覆盖调用了 `SFDateFormatting` 的 9 处，`Text(date, style:)` 的系统默认格式如仍有残留，需真机逐页核对。
- 仍未做的三项（与第二档收尾时一致，未变）：docker `.env`/Key 透传与 beat 拆分；同步水位服务端单调序号；插件 store 双引擎合并与鉴权体系。
- 仍需用户在真机上复核：Today 页刷新与稍后读入口；Feeds 页分类折叠、订阅详情拉取、删除确认；Search 页防抖搜索与保存检索可见；Library 页收藏/离线 PDF/标签/阅读历史点进详情、Zotero 同步页；Reader 页 ••• 菜单三操作、DOI 链接、全文/问答/图表、设备端失败兜底按钮；设置页 AI 引擎区状态行与“重新检查”按钮、插件页。编译时重点看 4 个新文件的 target 注册与 `OnDeviceAvailability` 的 `#if canImport(FoundationModels)` 两分支。
- 更正（2026-11-30 编译修复轮）：上文“Widget/Share 扩展未引用这三份 helper，按规则不编进扩展”是错的——Widget 与 Share 扩展都编 `OPMLParser.swift`，而它用 `UserFacingErrors.swift` 里的 `userFacingMessage` 与 `SafeURL`，所以 `UserFacingErrors.swift` 必须进两个扩展 target，见 §7f。

## 7f. 用户真机编译错误修复轮（2026-11-30；用户在 Mac 上编出 16 条错，逐条修完）

- 根因（最重要的一条）：`OPMLParser.swift` 的 7 条错（`userFacingMessage` / `SafeURL` 找不到）不是 app target 缺文件——app target 早就有 `UserFacingErrors.swift`。真正的原因是 Widget 与 Share 扩展 target 也编 `OPMLParser.swift`，却没编 `UserFacingErrors.swift`（提交的 pbxproj 是手维护的，扩展相里漏了它；`project.yml` 里扩展的 Core 是整目录引入，本来就会带上它，`xcodegen generate` 后不缺）。修法：pbxproj 里给 Widget 与 Share 各补一个 `UserFacingErrors.swift` 的 BuildFile（新 ID，各出现 2 次：定义 + 引用），4 个 Sources 相现在全有它；扩展其余文件已扫过，没有第二处用 app-only 符号（`SharedDigestStore` 等都在扩展相里）。
- `AIClient.swift:187`：异步闭包不能包进 `MainActor.run`（Xcode 26 重载决议失败）。已拆开：同步的 `MainActor.run` 只查 availability，建会话与 `respond(to:)` 改走 `Task { @MainActor in }`（无论该 SDK 下是否要求 MainActor 隔离都能编过）；顺序与文案不变（先查可用性、不可用时抛原来的中文原因）。
- `AIClient.swift:286`：`parseProviderJSON` 是 throwing 调用，漏了 `try`，已补。
- `ReadLater.swift:51`：`StoredReadLater` 的指定初始化器里调 `self.init` 委托，改成 `convenience init`；唯一调用点签名不变。其余 5 个 @Model 类（StoredPaper / StoredSubscription / StoredCollection / StoredHighlight / StoredPaperNote）已扫过，初始化器都是直接赋值，无第二处委托。
- `SFDateFormatting.swift:19/31/33/34`：`.abbreviated` / `.shortened` 是新 `FormatStyle` 的成员，不是 `DateFormatter.Style` 的（后者只有 `.none` / `.short` / `.medium` / `.long` / `.full`）。全文件改成 `date.formatted(Date.FormatStyle(...).locale(zhCN))`，显示不变（纯日期仍为 `2026年11月30日`，当日时间仍为 `20:18` 式）。全库其余 `DateFormatter` 用法已扫过，都是 `dateFormat` 字符串或合法 Style，无第二处。
- `HighlightTextView.swift:235/237`：`insertSibling` 只接受 `UIMenu` 不接受 `UIAction`。有标准编辑菜单那支把 action 包一层 `UIMenu(title: "", children: [action])` 再插 sibling；无菜单那支仍走 `insertChild(action, atEndOfMenu: .root)` 不变。全库 `UIMenuBuilder` 调用点已扫过，只有这一处。
- `ReaderFullText.swift:154/155`：`sourceLine` 的 `@ViewBuilder` 里混进了 `parts.append(...)`——builder 把无 else 的 if 当成条件 View 分支，`append` 返回的 `()` 不是 View。已把组装移到普通函数 `sourceParts()`，ViewBuilder 里只留 View；显示不变（来源名 + 缓存说明同一行）。其余 8 个新视图文件的 @ViewBuilder 已逐个读过，只有 View；`ReaderView.swift` 里的 `.append(` 都在普通 String 辅助函数（`readingEstimateText` / `bibTeX` / `ris`）里，不在 builder 里。
- 回归测试：`Backend/tests/test_compile_fixes_static.py` 新增 15 个（4 相成员、定义存在、MainActor.run 拆分、`try`、convenience init、@Model 扫查、FormatStyle、insertSibling 包 Menu、sourceLine 拆分、ViewBuilder 扫查），另把 `test_risk_sweep_static.py` 的扩展相计数 10 改成 11（补进 `UserFacingErrors.swift` 后各 11 个）。全量 `./run_tests.sh` **474 passed**（459 + 新增 15）。iOS 只做静态检查（54 个 Swift 文件括号平衡，剥离字符串/注释后计数），**本机无 Xcode，未编译**——本轮修完仍需用户在 Mac 上拉最新 main 重新编译验证。

## 7g. 用户真机编译错误第二批（2026-11-30；用户在新 main 上编出 4 条 + 追加 1 条，逐条修完）

- `ReaderView.swift:545`：非 Sendable 的 `AppState` 从主线程隔离上下文逃进 `withTimeout` 的 `@Sendable` 闭包。根因是闭包里直接读了 `appState.backendBaseURL`。修法：先在主线程上把地址取成局部字符串 `let backendBaseURL = appState.backendBaseURL`，闭包里只传这个 Sendable 的字符串（`client` 是 actor、`paper`/`engine` 是 Sendable 结构体/枚举，本来就能进）。没有为了消错把调用链改成 MainActor。其余 11 处 `withTimeout` 调用点已逐个读过：只传 URL、String、`APIClient`（actor）或调自身方法，编译器也只报了这一处，无第二处逃逸；`Task.detached` 全库 0 处。
- `SubscriptionDetailView.swift:191`：`await appState.ingestDetailPapers(...)` 后无异步操作——`ingestDetailPapers` 是同步的 @MainActor 方法，调用方 `load()` 也在主线程隔离里。已删掉多余的 `await`（不是异步调用被误删，方法签名是同步的）。
- `AISettingsView.swift:148`：同上，`OnDeviceAvailability.current()` 是同步的 @MainActor 静态方法，调用方也在主线程隔离里，已删掉多余的 `await`。
- `APIClient.swift:381`：`post()` 里的 `var components` 从没被改过（只读 `.url`），改成 `let`；`get()` 里的 `var components`（:338）改了 `queryItems`，保持 `var` 不动。
- `LibraryView.swift:289`（用户追加）：编译器在合理时间内推不出 `SavedPapersListView.body` 的类型——整个 body 是一个表达式：List 里套空状态（含 actions）+ ForEach 行里套 Button（动作闭包 + label 闭包 + 三元图标 + 三元颜色 + `PaperRowView`）再加 toolbar 与 alert。修法：行拆成独立的 `SavedPaperRowView` struct（只接 Bool 值，不接选择逻辑），空状态与 toolbar 拆成带明确类型的计算属性（`emptyStateView: some View` / `toolbarContent: some ToolbarContent`），行点按逻辑拆成 `handleRowTap(_:)`；显示与交互不变（收藏、选择、对比、打标签、空状态、工具栏全保留原样）。扫查：ReaderView 的 body 早已按区拆成子视图/计算属性，FeedsView 的行早已是 `SubscriptionRow`，TodayView 只有 198 行且条件简单；LibraryView 其余列表（离线 PDF、标签、阅读历史）都是简单行，无嵌套三元选择逻辑——无第二处超时风险。
- 同类问题再扫结果：全库 `await` 已逐个核对（152 处），其余都是真正的异步调用（`refreshToday`、`Store.syncSubscriptions`、`fetchFeed`、`get`/`post`、`service.status/pull/push` 等）；`var` 声明已逐个核对，只有 APIClient:381 这一处从没被改过（其余 `var request` 都设了请求头、`var installed`/`var knownIDs` 都有原地修改）。
- 回归测试：`Backend/tests/test_compile_fixes_static.py` 新增 6 个（地址先取后传、两处删 `await`、post 的 `let components`、行拆分、冗余 `await` 扫查）。iOS 只做静态检查，**本机无 Xcode，未编译**——本轮修完仍需用户在 Mac 上拉最新 main 重新编译验证。
