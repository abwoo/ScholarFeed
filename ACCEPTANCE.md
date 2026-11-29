# ScholarFeed 验收清单

> 14 项原文验收，逐项状态：**通过 / 部分通过 / 未通过**。状态截至 2026-11-30 联调收尾（子代理 D 独立重跑验证）。证据只写联调 D 亲自跑过或读过代码确认的；凡写“未验证”即无证据，不谎报。
>
> 约定：**通过** = 有真实证据且无已知缺口；**部分通过** = 核心已实现且有测试/实测证据，但有明确未闭合缺口；**未通过** = 关键证据缺失或功能未实现。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科；切口是验证用的测试集，不是默认值。

## (1) OPML 导入导出 — 部分通过

- 证据：`Backend/adapters/rss/opml.py`（`parse_opml` / `export_opml`）；`POST /feeds/opml/import` 返回真实解析计数；`seeds/seed_demo.py`（默认 dry-run，只打印 5 条公开演示源）；`test_opml.py` 通过（计入 Backend 29 passed）。
- 缺口：`GET /feeds/opml/export` 目前导出空订阅（未接数据库）；非 dry-run 入库未执行过。

## (2) 识别解析 RSS/Atom/JSON Feed — 通过

- 证据：`adapters/rss/parser.py`；`test_rss_parse.py` 通过；Feed Health 抽测 10 条真实 URL 全部返回 HTTP 200 且 8 条解析出条目（见 (3)）。
- 缺口：无（解析层面）。全量普查未跑，见 (3)。

## (3) 检测失效订阅源及解析异常 — 部分通过

- 证据：`adapters/rss/health.py`（HTTP 状态、重定向、XML 形态、解析成功率、空/过期判定）；`test_feed_health.py` 通过；2026-11-30 抽测 10 条真实 URL：**8 条 ok**（ScienceDirect RSS 4 条、ACM eTOC 3 条、arXiv API 1 条），**2 条 empty**（`rss.arxiv.org/rss/physics.med-ph`、`rss.arxiv.org/rss/q-bio.NC`，HTTP 200 但 0 项）。
- 缺口：抽测只覆盖少量源；全量普查未跑；健康结果未持久化到 `FeedHealth` 表，`GET /health/feeds` 仍为空占位。

## (4) 订阅真实 Google Scholar Alert — 未通过

- 证据：iOS 只给配置向导与官方入口（scholar.google.com），不代登、不存第三方密码；EmailWorker 有 `scholar` 解析器且 `scholar_alert_10.eml`（10 合 1 拆分）测试通过。
- 原因：**无真实 Scholar 提醒邮件跑通过**；Cloudflare 未部署、IMAP 未实测；“订阅真实 Alert” 的端到端链路（真实邮件 → 解析 → 入库 → iOS 可见）一条都没通。

## (5) 接收并拆解 PubMed/Scopus/WoS Alert — 部分通过

- 证据：解析器 `pubmed` / `scopus` / `wos` 均已实现，各有自造样本（`pubmed_alert_2.eml`、`scopus_alert_2.eml`、`wos_alert_2.eml`）与通过的测试（计入 EmailWorker 27 passed）。
- 缺口：全部只在自造样本上验证，**无真实邮件**；Scopus / WoS API 未验证；解析结果进库接线未做（`adapters/email/` 为占位）。

## (6) CNKI 可用订阅渠道实际验证与接入 — 未通过

- 证据：`parsers/cnki.py` 已实现，`cnki_alert_2.eml` 自造样本测试通过。
- 原因：CNKI **无公开 API/RSS**；解析器基于假设格式写成，真实邮件格式从未验证；无任何可用订阅渠道被实际验证或接入。

## (7) 解析期刊官网 TOC 邮件 — 部分通过

- 证据：解析器 `springer_nature_toc` / `elsevier_toc` / `wiley_toc` 已实现，各有自造样本与通过的测试；路由规则已处理 Elsevier 域共享与通用 TOC 主题的误判。
- 缺口：全部只在自造样本上验证，无真实 TOC 邮件；进库接线未做。

## (8) 订阅预印本平台 — 部分通过

- 证据：适配器 `arxiv`、`biorxiv_medrxiv`、OSF 已实现；OPML 导入以用户自己的 OPML 文件为准，出厂不预置；Feed Health 抽测中 arXiv API 查询真实返回 15 项（ok）。
- 缺口：适配器均未跑过真实网络调用（抽测的 arXiv API 是 RSS 健康检查直连，不是适配器本身）；Research Square / SSRN 为 NEEDS_AUTH 未验证。

## (9) 跨来源去重与版本关联 — 部分通过

- 证据：`deduplication/dedup.py`（DOI/PMID/arXiv 精确 + 标题相似度 rapidfuzz）；`test_doi_dedup.py`、`test_title_similarity.py` 通过；`PaperVersion` 关联预印本/正式版（不合并、不删除）；iOS `Core/Deduplication.swift` 亦有 DOI 优先的去重键。
- 缺口：去重只在单元测试数据上验证，未在真实多源入库数据上跑过；`paper_ids` 的版本关联未端到端验证。

## (10) 查看/收藏/搜索/阅读论文 — 部分通过

- 证据：iOS 七个功能区（Today / Feeds / Library / Reader / Search / AddFeed / Settings）代码完整；`Paper` 模型、收藏（Bookmark）、阅读状态（ReadingState）、本地搜索（`SearchEngine.swift`）均已实现；后端 `GET /papers/` 真实可通（SQLite TestClient 验证）。
- 缺口：iOS **未在 Xcode 编译、未在真机验证**；后端 `GET /search` 的 `results` 恒为空（未接库）；前后端联调只验证到 `fetchToday()` 的数据通路（TestClient 级），未在真机/模拟器上跑通。

## (11) PDF 管理与离线阅读 — 部分通过

- 证据：后端 `PDFAsset` 模型（仅开放获取来源）；iOS Reader 有 PDF 入口与 BibTeX 导出代码；本地 RSS 模式可离线读已缓存内容。
- 缺口：未在真机验证；PDF 下载/缓存/离线阅读全流程未端到端跑过；无真实 PDF 样本验证。

## (12) 后端持续更新并接收 iOS 推送 — 未通过

- 证据：Celery beat 已配置（日报 08:30、`poll_tier1` 每小时）；`scheduler/tasks.py` 任务函数存在。
- 原因：**持续更新未跑过**（`docker compose up` 未跑、beat 未启动、日报取数未接线——`generate_daily_digest` 以空论文列表生成）；**推送完全未实现**（`notifications/apns.py` 为占位，调用即抛 `APNsNotConfigured`，无 APNs 凭证）。

## (13) 所有订阅适配器具备真实样本与自动化测试 — 部分通过

- 证据：Backend pytest **29/29 通过**（联调 D 独立重跑，7 个测试文件）；EmailWorker pytest **27/27 通过**（联调 D 独立重跑，14 个测试文件）；EmailWorker 有 11 封自造样本；RSS 解析、OPML、去重、Crossref 退避均有测试。
- 缺口：“真实样本”不成立——样本全部为自造/假数据，无真实订阅源样本；API 路由无测试；适配器无真实网络调用测试。

## (14) 所有核心功能在 iPhone 真机验证通过 — 未通过

- 原因：**零真机验证**。iOS 未在 Xcode 编译（本机无 swiftc / xcodebuild），后端未跑过 docker，真机联调从未进行。

## 汇总

| 状态 | 项 |
|---|---|
| 通过 | (2) |
| 部分通过 | (1)(3)(5)(7)(8)(9)(10)(11)(13) |
| 未通过 | (4)(6)(12)(14) |

**一句话结论**：代码与测试骨架已就位、契约已对齐，但所有需要真实环境（Xcode、docker、真机、真实邮件、真实 API Key）的验证一项都没做完；下一步的全部工作都是“在真实环境里跑通”，不是再写代码。
