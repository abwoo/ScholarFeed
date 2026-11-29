# 已知限制与未验证项

> 截至 2026-11-30 联调收尾。本文件只列事实：凡写“未验证”的，都是联调 D 亲自确认过没有证据的；凡写“已验证”的，证据在 `ACCEPTANCE.md` 与各文档的验证记录里。
>
> 通用原则：ScholarFeed 是通用产品，出厂空状态，不预置任何个人订阅；个人订阅基线不在本仓库。
>
> 验证路线：以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科。切口只是验证用的测试集，不是产品默认值。

## 1. 未验证（按风险排序）

| # | 事项 | 现状 | 闭合条件 |
|---|---|---|---|
| 1 | iOS 编译 | 未在 Xcode 编译；本机无 `swiftc` / `xcodebuild`。只做静态检查：25 个 Swift 文件括号平衡全通过、3 个 plist 有效、`project.yml` YAML 有效 | 在 Mac 上 `xcodegen generate` → ⌘R → ⌘U |
| 2 | iPhone 真机 | 全部核心功能未在真机验证 | 真机走查 Today → Feeds → Reader 全流程 |
| 3 | `docker compose up` | 未跑；本机无 docker | 在有 docker 的机器上 `docker compose up --build`，确认四服务健康 |
| 4 | FastAPI 真实启动 | 未跑 uvicorn 独立进程、未跑 Postgres 下的启动；只用 SQLite TestClient 验证过应用可启动、路由可通 | `docker compose up` 后 `curl localhost:8000/health` |
| 5 | 演示种子非 dry-run 入库 | 只跑过 dry-run；写库路径未执行 | Postgres 就绪后 `seed_demo.py --write` 跑一次并核对行数为 5 |
| 6 | 日报取数接线 | `scheduler/tasks.py:generate_daily_digest` 以空论文列表生成日报（结构正确、内容为空）；`Digest` 行不持久化 | 接 DB 取数 + 写 `Digest` 行 + 08:30 beat 实测 |
| 7 | 搜索接库 | `GET /search` 的 `results` 恒为空 | 接 Postgres FTS / pgvector 查询 |
| 8 | 真实网络调用（适配器） | 2026-11-30 EEG/BCI 切口验证已跑过真实请求：PubMed、arXiv API、bioRxiv API、Europe PMC REST、JNE RSS、Nature 主刊/主题 RSS（见 `Documentation/validation-eeg-bci.md`）；Crossref / OpenAlex / Semantic Scholar / OSF 仍未跑真实查询 | 逐个剩余适配器跑真实查询并记录 |
| 9 | 邮件真实验证 | 全部 10 个解析器只在自造样本上通过；无真实邮件跑通过 | 用户提供真实提醒邮件逐源验证 |
| 10 | Cloudflare 部署 | `cloudflare_worker.js` 未部署 | 用户提供 Cloudflare 托管域名 + 转发/目标地址 |
| 11 | IMAP 实测 | 未连过真实邮箱 | 配好转发地址后实测收件 |
| 12 | APNs 推送 | 占位；调用即抛 `APNsNotConfigured` | Apple 开发者账号 + .p8 密钥 |
| 13 | Scopus / WoS | API 未验证；解析器只有邮件样本 | 机构授权 Key + 真实 API 调用 |
| 14 | CNKI | 无公开 API/RSS；解析器基于假设格式 | 用户发一封真实 CNKI 提醒邮件验证格式 |
| 15 | IEEE / ScienceDirect / Research Square / SSRN | 全部 NEEDS_AUTH，无 Key 未验证 | 各自的 API Key / 机构授权 |

## 1a. 分类缺口已修（机制层，2026-11-30）

- 旧问题：5 个硬编码簇换学科即失效（经济/数学 92 条里 72 条无簇，命中多为子串误判）。
- 现状：`Backend/intelligence/classification.py` 已重写为机制层——无内置簇（出厂默认空）、用户自定义簇（数据，`ResearchInterest.cluster` 分组）、来源学科标签（数据文件 `discipline_map.json`，查不到不猜）、词边界 + 最长短语优先 + 规则复数、未命中归 Uncategorized。原簇只以示例形式留在 `example_clusters.json`，且已删裸通用词。三轮真实池复测见 `Documentation/validation-econ-math.md` §8。
- 仍在的诚实局限：覆盖率取决于用户定义的簇和来源的学科标签；不规则复数（matrix → matrices）仍会漏；来源层面已确定主题的拉取仍建议不要再过严格标题/摘要词过滤。

## 2. 已知功能缺口（代码里明确标出的占位）

- `GET /feeds/` 返回空列表占位（订阅源列表未从 `SubscriptionSource` 接线）。
- `GET /feeds/opml/export` 导出空订阅（未接数据库）。
- `GET /health/feeds` 返回空列表占位（健康检查结果未持久化展示）。
- `GET /subscriptions/` 为后端形状，与 iOS `Subscription` 类型不匹配（整数 id vs UUID；缺 feedURL 等字段）——二期需映射层。
- iOS：无 AppIcon / Assets.xcassets；Widget 显示“尚未同步今日日报”（数据未打通）；分享扩展的 `pendingSharedURL` 主 App 未在启动时读取；OPML 导入仅更新内存态（未调 `Store.upsertSubscriptions` 持久化）；AI 摘要无后端端点。
- `GET /papers/{id}` 查不到时返回 200 + `{"error": "not found"}`（历史行为；规范做法应为 404，暂未改，避免静默改契约）。

## 3. 抽测中发现的真实问题

- `rss.arxiv.org/rss/physics.med-ph` 与 `rss.arxiv.org/rss/q-bio.NC`：HTTP 200 但解析出 0 项，`check_feed` 判为 `empty`（2026-11-30 抽测）。可能原因：该分类近期无新内容，或 `rss.arxiv.org` 对该路径返回空 feed；需后续复查，不宜直接判为失效源。
- 已失效的订阅地址（DEPRECATED，2026-11-30 复测）：`nature.com/nneuro.rss`（303 跳转到登录页、跟随后 404）；替代地址 `nature.com/subjects/neuroscience.rss`（30 项，ok）与 `nature.com/neuro.rss`（8 项，ok）可用。Europe PMC search RSS（`europepmc.org/searchrss`）本机云端 IP 被 Cloudflare 403 拦，REST API 仍是支持的路径，403 不代表源已死。
- EmailWorker 测试必须从项目根目录跑（`tests/conftest.py` 用包名导入 `EmailWorker.mime`）；在 `EmailWorker/` 内跑会报 `ModuleNotFoundError`。这是调用方式问题，不是代码 bug。
- 本机跑测试需 `PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest`，因 pytest / beautifulsoup4 是 pip `--user` 装到用户目录的，不在系统 Python 路径里；直接 `python3 -m pytest` 会报 `No module named pytest`。

## 4. 全局禁令遵守情况

- 未编造任何论文、DOI、API Key（测试用的 `10.1234/test.5678` 为联调临时数据，仅存在于 `/tmp` 的测试库中，不在仓库代码里）。
- 未爬 Google Scholar；未绕付费墙；PDF 只接受开放获取来源（`PDFAsset.source` 字段注明）。
- Scopus / WoS / CNKI 未验证处均已在本文、`ACCEPTANCE.md`、`Documentation/mail-to-feed.md` 中写清。
