# 已知限制与未验证项

> 截至 2026-11-30 D 组收尾。本文件只列事实：凡写“未验证”的，都是亲自确认过没有证据的；凡写“已修”的，证据在 `ACCEPTANCE.md` 与各测试文件里。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。
>
> 验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科。切口只是验证用的测试集，不是产品默认值。

## 1. 留给用户在 Mac 上做的事（全部需要真实环境，云端做不了）

按依赖排序：先 1–4 跑通后端与 App，再 5–7 跑通邮件与推送。

| # | 事项 | 需要什么 | 闭合条件 |
|---|---|---|---|
| 1 | iOS 编译 | Mac + Xcode 26（`cd iOS && xcodegen generate`，需先 `brew install xcodegen`） | `⌘R` 跑起来、`⌘U` 跑通 iOS 测试（4 组） |
| 2 | iPhone 真机验证 | 真机 + 开发者账号（免费个人账号可先跑通调试） | 真机走查 Today → Feeds → Reader 全流程，确认 (14) |
| 3 | `docker compose up` | 有 docker 的机器；`cp Infrastructure/.env.example Infrastructure/.env`（只填占位，不写真实 Key） | `docker compose up --build`，四服务（api / worker / postgres / redis）健康 |
| 4 | 后端真实启动 + 建表懒加载验证 | 同 3；Postgres 就绪 | `curl localhost:8000/health` 200；`GET /feeds/` 200 且建表已由首次 DB 请求自动完成（`api/deps.py` 懒加载，只在 SQLite 上测过，Postgres 上须复核一次）；`seed_demo.py --write` 跑一次并核对入库 5 条 |
| 5 | Celery beat 实跑 | 同 3；Redis 就绪 | beat 启动后 08:30 日报真实生成且 `Digest` 行入库；`poll_tier1` 每小时轮询有日志 |
| 6 | 真实邮件验证 | 用户提供真实提醒邮件（逐源转发一封即可：Scholar / PubMed / Scopus / WoS / TOC / CNKI 各一封） | 10 个解析器逐个在真实邮件上跑通，格式与自造样本不一致处以真实邮件为准修正 |
| 7 | Cloudflare 部署 + IMAP 实测 | Cloudflare 托管域名 + 转发/目标地址；邮箱 IMAP 授权 | `cloudflare_worker.js` 部署后真实邮件到达并解析入库；IMAP 拉取实测通过 |
| 8 | APNs 推送 | Apple 开发者账号（$99/年）+ .p8 密钥 + key id + team id | `notifications/apns.py` 接入真实发送，日报就绪推送到达真机 |

## 2. 未验证（不依赖 Mac 也能做，但还没做）

| # | 事项 | 现状 | 闭合条件 |
|---|---|---|---|
| 1 | 适配器真实网络调用 | 2026-11-30 EEG/BCI 切口验证已跑过真实请求：PubMed、arXiv API、bioRxiv API、Europe PMC REST、JNE RSS、Nature 主刊/主题 RSS（见 `Documentation/validation-eeg-bci.md`）；Crossref / OpenAlex / Semantic Scholar / OSF 仍未跑真实查询 | 逐个剩余适配器跑真实查询并记录 |
| 2 | 全量订阅源普查 | 健康检查只抽测 10 条真实 URL（8 ok、2 empty） | 全量源跑 `check_feed` 并记录 |
| 3 | 真实多源去重 | 去重只在单元测试数据上验证 | 真实多源入库后核对去重结果与版本关联 |
| 4 | Scopus / WoS API | API 未验证；解析器只有邮件样本 | 机构授权 Key + 真实 API 调用 |
| 5 | CNKI | 无公开 API/RSS；解析器基于假设格式 | 用户发一封真实 CNKI 提醒邮件验证格式（见 §1-6） |
| 6 | IEEE / ScienceDirect / Research Square / SSRN | 全部 NEEDS_AUTH，无 Key 未验证 | 各自的 API Key / 机构授权 |
| 7 | PDF 全流程 | 无真实 PDF 样本验证 | 真机下载/缓存/离线阅读跑通 |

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

- `GET /search` 的 `mode=semantic` 明确报 `semantic_available: false`、不编结果：无 embedding 提供方，需接向量模型后才可用（不是 bug，是诚实缺口）。
- `enrichment/enrich.py`（Crossref / OpenAlex 补全）未接入任何路由或任务：能力在，调用方没有，留待后续接线时启用，不删。
- `EmailWorker/forwarder.py` 的 IMAP 拉取路径存在，但 `worker.py` 入口不经过它；IMAP 实测（§1-7）时再决定接线方式。
- iOS：无 AppIcon / Assets.xcassets；Widget 显示“尚未同步今日日报”（数据未打通）；OPML 导入的分组只存内存（无 `StoredCollection` 模型）；`AISummaryProvenanceLabel.Basis.fullText` 已无调用方（摘要端点只支持基于摘要），组件本身保留。
- 语义搜索与推送之外的占位：`notifications/apns.py`（见 §1-8）、`adapters/email/`（薄接口占位，解析在 EmailWorker）。

## 5. 抽测中发现的真实问题

- `rss.arxiv.org/rss/physics.med-ph` 与 `rss.arxiv.org/rss/q-bio.NC`：HTTP 200 但解析出 0 项，`check_feed` 判为 `empty`（2026-11-30 抽测）。可能原因：该分类近期无新内容，或 `rss.arxiv.org` 对该路径返回空 feed；需后续复查，不宜直接判为失效源。
- 已失效的订阅地址（DEPRECATED，2026-11-30 复测）：`nature.com/nneuro.rss`（303 跳转到登录页、跟随后 404）；替代地址 `nature.com/subjects/neuroscience.rss`（30 项，ok）与 `nature.com/neuro.rss`（8 项，ok）可用。Europe PMC search RSS（`europepmc.org/searchrss`）本机云端 IP 被 Cloudflare 403 拦，REST API 仍是支持的路径，403 不代表源已死。

## 6. 全局禁令遵守情况

- 未编造任何论文、DOI、API Key（测试用的 `10.1234/test.5678` 仅存在于测试代码与一行路由注释的示例中，不在业务逻辑里）。
- 未爬 Google Scholar；未绕付费墙；PDF 只接受开放获取来源（`PDFAsset.source` 字段注明）。
- Scopus / WoS / CNKI 未验证处均已在本文、`ACCEPTANCE.md`、`Documentation/mail-to-feed.md` 中写清。
- 本轮推库前已 grep 核查：无个人订阅清单、关键词清单或 OPML 数据进库；`abwoo` 只出现在 GitHub 组织名与 Bundle ID 前缀（`com.abwoo.scholarfeed`，自 0.1.0 起即是公开标识）。
