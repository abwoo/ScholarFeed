# ScholarFeed 路线图

> 路线图 01–07（按任务书）。状态截至 2026-11-30 联调收尾；每项状态见 `ACCEPTANCE.md`（14 项验收清单）。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅。
>
> 验证路线：通用架构 + 空默认 + **EEG/BCI 首个验证切口（validation vertical）** + 之后扩全学科。先以 EEG/BCI 方向跑通订阅、去重、日报全流程（订阅 → 聚合 → 阅读 → 日报），验证通过后再把同一套流程推广到其他学科。切口只是验证用的测试集，不是产品默认值：不写成默认分类、默认订阅或默认示例；界面示例保持跨学科通用。

## 01 · 订阅与导入（核心已通，待真实入库）

- [x] OPML 解析/导出：`Backend/adapters/rss/opml.py`（`parse_opml` / `export_opml`），API 端点 `POST /feeds/opml/import`、`GET /feeds/opml/export` 已通。
- [x] 演示种子脚本已通用化：`Backend/seeds/seed_demo.py`（5 条公开演示源，默认 dry-run，不预置任何个人订阅）。
- [ ] 非 dry-run 入库：种子脚本写库路径尚未真实跑过（需 Postgres）。
- [x] OPML 导入/导出接数据库（A/D 组 2026-11-30）：导出库内真实订阅；导入解析并持久化为 `Subscription` + `SubscriptionSource`，二次导入按 URL 去重。

## 02 · 订阅源健康与解析

- [x] RSS/Atom 解析：`adapters/rss/parser.py`，RSS/Atom/JSON Feed 识别。
- [x] Feed Health 检查：`adapters/rss/health.py`（HTTP 状态、重定向、XML 形态、解析成功率、空/过期判定）；2026-11-30 抽测 10 条真实 URL：8 条 ok，2 条 empty（`rss.arxiv.org` 的 `physics.med-ph`、`q-bio.NC`，HTTP 200 但 0 项）。
- [ ] 全量健康普查：未跑（抽测只覆盖少量源）。首个验证切口为 EEG/BCI 方向的订阅源。
- [x] 健康结果持久化到 `FeedHealth` 表并在 `GET /health/feeds` 展示（A 组 2026-11-30）；定时检查在 beat 下实跑仍待验证。

## 03 · 邮件提醒入站

- [x] 10 个解析器 + 路由 + 27 个测试（自造样本），见 `Documentation/mail-to-feed.md`。
- [ ] 真实邮件验证、Cloudflare 部署、IMAP 实测、CNKI 真实格式验证（均未做，缺域名与真实邮件）。
- [ ] 解析结果接入 Backend（`adapters/email/` 为占位）。

## 04 · 学术来源适配器

- [x] 已实现：arXiv、bioRxiv/medRxiv、PubMed、Crossref（含 429 退避）、OpenAlex、Europe PMC、Semantic Scholar、OSF。
- [ ] NEEDS_AUTH（未验证、无 Key）：IEEE、ScienceDirect、Research Square、SSRN。Scopus / WoS API 未验证。CNKI 无公开渠道。
- [ ] 真实网络调用：Crossref / OpenAlex / Semantic Scholar / OSF 仍未跑真实查询；PubMed、arXiv API、bioRxiv API、Europe PMC REST 已在 EEG/BCI 切口验证中跑过真实请求（见 `Documentation/validation-eeg-bci.md`）。

## 05 · 论文处理：去重、版本、相关度、日报

- [x] DOI/PMID/arXiv 精确去重 + 标题相似度（rapidfuzz），测试覆盖。
- [x] 预印本/正式版以 `PaperVersion` 关联（不合并、不删除）。
- [x] 相关度评分、分类、日报模板（`intelligence/`）。
- [x] 日报取数接线（A 组 2026-11-30）：`generate_daily_digest` 接 DB 取数并持久化 `Digest` 行，同日二次运行不重复；beat 下实跑仍待验证。
- [x] 搜索接库（A 组 2026-11-30）：`GET /search` 走 Postgres FTS（SQLite 下 LIKE 回退）；`mode=semantic` 明确报不可用、不编结果。

## 06 · iOS 客户端

- [x] 29 个文件、25 个 Swift 文件 2920 行；XcodeGen（`project.yml`，4 个 target）；iOS 26+、Swift 6、零第三方依赖；SwiftData 持久化；Today / Feeds / Library / Reader / Search / AddFeed / Settings 七个功能区 + Widget + Share Extension。
- [x] 契约对齐（2026-11-30 联调 D）：`/api/v1` 双挂、Paper 字符串 id、digest 结构化列表；`APIClient.fetchToday()` 已改走 `GET /api/v1/digests/today`。
- [ ] **未在 Xcode 编译**：本机无 `swiftc` / `xcodebuild`（Linux）；只做了括号平衡（25 文件全通过）、3 个 plist 有效性、`project.yml` YAML 有效性检查。首次在 Mac 上必做：`xcodegen generate` → ⌘R → ⌘U（4 组测试）→ 真机走查。
- [ ] 剩余 iOS 缺口（见 `iOS/README.md` 遗留问题）：无 AppIcon / Assets.xcassets；Widget 数据未打通。已闭环（B 组 2026-11-30）：分享扩展交接、OPML 导入持久化、subscriptions 形状对齐、search 接库、AI 摘要端点。

## 07 · 部署与推送

- [x] `docker-compose.yml`（postgres + redis + api + worker）、`Backend/Dockerfile`、`Infrastructure/init.sql`、`.env.example`（仅占位）。
- [ ] `docker compose up` 未跑（本机无 docker）；FastAPI 真实启动未跑（只用 SQLite TestClient 验证过应用可启动、路由可通）；Postgres 下的启动未验证。
- [ ] APNs 未配置：`notifications/apns.py` 为占位，调用即抛 `APNsNotConfigured`；需 Apple 开发者账号（.p8 密钥、Key ID、Team ID、Bundle ID）。
- [ ] iPhone 真机验证：全部核心功能均未在真机验证（见 `ACCEPTANCE.md` 第 14 项）。
