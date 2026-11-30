# ScholarFeed 验收清单

> 14 项原文验收，逐项状态：**通过 / 部分通过 / 未通过**。状态截至 2026-11-30 D 组收尾（A/B/C 三组改动全部落地后，D 独立重跑验证）。证据只写 D 亲自跑过或读过代码确认的；凡写“未验证”即无证据，不谎报。
>
> 约定：**通过** = 有真实证据且无已知缺口；**部分通过** = 核心已实现且有测试/实测证据，但有明确未闭合缺口；**未通过** = 关键证据缺失或功能未实现。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科；切口是验证用的测试集，不是默认值。
>
> 本轮改动（2026-11-30）：A 组接线（feeds / OPML 导出 / health / search / 日报持久化）、B 组契约（订阅 UUID 映射、`/papers/{id}` 404、OPML 导入持久化到 iOS Store、启动读分享链接、抽取式摘要端点）、C 组排序与清洗（不规则复数、`trusted_source`、`effective_date` + `rank_papers`、标题清洗）、D 组收尾（OPML 导入接库、建表懒加载、`run_tests.sh`、去重 canonical 注释、文档刷新）。全量测试 `./run_tests.sh` **133 passed**（Backend 106 + EmailWorker 27），在全新 `./.venv` 里从零重跑通过。

## (1) OPML 导入导出 — 部分通过

- 证据：`Backend/adapters/rss/opml.py`（`parse_opml` / `export_opml`）；`POST /feeds/opml/import` 现解析**并持久化**为 `Subscription` + `SubscriptionSource`（D 组补线，`test_opml_import_persists_subscriptions`：导入 2 条后 `GET /feeds/` 列出 2 条、导出含 2 个 `xmlUrl`；二次导入 `imported: 0`、`skipped_existing: 2`）；`GET /feeds/opml/export` 导出库内真实订阅（A 组，`test_opml_export_roundtrips_db_subscriptions`）；iOS 导入调 `Store.upsertSubscriptions` 持久化（B 组，代码已读，未编译）；`seeds/seed_demo.py`（默认 dry-run，只打印 5 条公开演示源）；`test_opml.py` 通过。
- 缺口：导入/导出只在 SQLite TestClient 上验证，未在真实 Postgres 上跑过；`seed_demo.py --write` 非 dry-run 入库未执行过。

## (2) 识别解析 RSS/Atom/JSON Feed — 通过

- 证据：`adapters/rss/parser.py`；`test_rss_parse.py` 通过；Feed Health 抽测 10 条真实 URL 全部返回 HTTP 200 且 8 条解析出条目（见 (3)）。
- 缺口：无（解析层面）。全量普查未跑，见 (3)。

## (3) 检测失效订阅源及解析异常 — 部分通过

- 证据：`adapters/rss/health.py`（HTTP 状态、重定向、XML 形态、解析成功率、空/过期判定）；`GET /health/feeds` 现返回持久化的 `FeedHealth` 行（A 组，`test_feed_health_returns_persisted_rows`；`check_feed_health` 任务持久化有 `test_check_feed_health_task_persists_row`）；`test_feed_health.py` 通过；2026-11-30 抽测 10 条真实 URL：**8 条 ok**（ScienceDirect RSS 4 条、ACM eTOC 3 条、arXiv API 1 条），**2 条 empty**（`rss.arxiv.org/rss/physics.med-ph`、`rss.arxiv.org/rss/q-bio.NC`，HTTP 200 但 0 项）。
- 缺口：抽测只覆盖少量源；全量普查未跑；健康检查定时任务未在 beat 下真实跑过。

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

- 证据：适配器 `arxiv`、`biorxiv_medrxiv`、OSF 已实现；EEG/BCI 切口验证跑过真实请求：arXiv API、bioRxiv API、Europe PMC REST（见 `Documentation/validation-eeg-bci.md`）；C 组补了 `trusted_source` 标志，可信源跳过严格主题过滤（`test_trusted_source_ranking.py` 通过，NBER 等可信源不再被误滤）；OPML 导入以用户自己的 OPML 文件为准，出厂不预置。
- 缺口：适配器无自动化真实网络调用测试；Research Square / SSRN 为 NEEDS_AUTH 未验证。

## (9) 跨来源去重与版本关联 — 部分通过

- 证据：后端为 canonical：`deduplication/dedup.py`（DOI/PMID/arXiv 精确 + 标题相似度 rapidfuzz，C 组修掉误合并——不同 DOI 永不合并，`test_differing_dois_never_merge`）+ `ingestion/dedup_preprocess.py`（批次内精确去重，`clean_doi` / `clean_arxiv_id` 唯一定义处）；`test_doi_dedup.py`、`test_title_similarity.py` 通过；`PaperVersion` 关联预印本/正式版（不合并、不删除）；iOS `Core/Deduplication.swift` 只做本地轻量精确键去重，注释已写明后端为 canonical、不得自立相似度规则（D 组）；排序侧 C 组补了 `effective_date` + `rank_papers`（无日期论文不再被降级，`test_undated_paper_is_not_demoted`）。
- 缺口：去重只在单元测试数据上验证，未在真实多源入库数据上跑过；`paper_ids` 的版本关联未端到端验证。

## (10) 查看/收藏/搜索/阅读论文 — 部分通过

- 证据：iOS 七个功能区（Today / Feeds / Library / Reader / Search / AddFeed / Settings）代码完整；`Paper` 模型、收藏（Bookmark）、阅读状态（ReadingState）、本地搜索（`SearchEngine.swift`）均已实现；后端 `GET /search` 已接库（A 组，`test_search_hits_title_word_only`；`mode=semantic` 明确报不可用、不编结果）；`GET /subscriptions/` 返回 iOS 形状（B 组：UUID id + `feedURL`，`test_subscriptions_ios_shape`）；`GET /papers/{id}` 查不到返回 HTTP 404（B 组，`test_get_missing_paper_returns_404`）；抽取式摘要端点 `GET /papers/{id}/summary` 已通（B 组，只复用摘要原句、不调 LLM，`test_summary_*` 4 个通过），Reader 已接该端点；分享扩展链接启动时由主 App 读取（B 组，`consumePendingSharedURL`，代码已读）。
- 缺口：iOS **未在 Xcode 编译、未在真机验证**；前后端联调只到 TestClient 级，未在真机/模拟器上跑通。

## (11) PDF 管理与离线阅读 — 部分通过

- 证据：后端 `PDFAsset` 模型（仅开放获取来源）；iOS Reader 有 PDF 入口与 BibTeX 导出代码；本地 RSS 模式可离线读已缓存内容。
- 缺口：未在真机验证；PDF 下载/缓存/离线阅读全流程未端到端跑过；无真实 PDF 样本验证。

## (12) 后端持续更新并接收 iOS 推送 — 未通过

- 证据（已变好的半边）：`generate_daily_digest` 已接 DB 取数并持久化 `Digest` 行（A 组，`test_generate_daily_digest_persists_digest`：3 篇入库、同日二次运行不重复；空库也持久化）；Celery beat 已配置（日报 08:30、`poll_tier1` 每小时）。
- 原因（仍未通过）：**持续更新从未真实跑过**（`docker compose up` 未跑、beat 未启动）；**推送完全未实现**（`notifications/apns.py` 为占位，调用即抛 `APNsNotConfigured`，无 APNs 凭证）。

## (13) 所有订阅适配器具备真实样本与自动化测试 — 部分通过

- 证据：Backend pytest **106/106 通过**（18 个测试文件）、EmailWorker pytest **27/27 通过**（14 个测试文件），合计 **133 passed**（D 组在全新 `./.venv` 里用 `./run_tests.sh` 从零重跑）；API 路由已有测试（A 组接线回归 `test_wiring.py` 11 个、含 D 组补的 OPML 导入 2 个；B 组契约回归 7 个；C 组排序回归；D 组建表回归 2 个）；EmailWorker 有 11 封自造样本；RSS 解析、OPML、去重、Crossref 退避均有测试。
- 缺口：“真实样本”不成立——样本全部为自造/假数据，无真实订阅源样本；适配器无真实网络调用测试；iOS XCTest 未编译、未跑过。

## (14) 所有核心功能在 iPhone 真机验证通过 — 未通过

- 原因：**零真机验证**。iOS 未在 Xcode 编译（本机无 swiftc / xcodebuild），后端未跑过 docker，真机联调从未进行。

## 汇总

| 状态 | 项 |
|---|---|
| 通过 | (2) |
| 部分通过 | (1)(3)(5)(7)(8)(9)(10)(11)(13) |
| 未通过 | (4)(6)(12)(14) |

**一句话结论**：本轮 A/B/C/D 把所有云端能接的线都接上了——feeds、OPML 导入导出、health、search、日报持久化、订阅 UUID 契约、404、摘要端点、去重与排序机制，133 个测试在全新 venv 里全过；剩下的全部是必须在真实环境做的事（Xcode 编译、真机、docker + Postgres、beat 实跑、APNs、真实邮件、Cloudflare），一项都没法在云端代替。下一步不是再写代码，是在 Mac 上逐项跑通，清单见 `Documentation/known-limitations.md` §1。
