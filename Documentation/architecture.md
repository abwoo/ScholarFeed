# ScholarFeed 架构

> 版本：0.1.0（联调收尾 2026-11-30）。定位：Academic Feed Reader —— Reeder 的阅读体验 + Feedly 的订阅能力 + Google Scholar 的学术追踪。通用产品：出厂不预置任何订阅，用户自行添加。

## 1. 总览

```
                    ┌──────────────────┐
                    │  iOS App (Swift) │  SwiftData 本地库 + 本地 RSS 直读
                    │  iOS 26+, Swift 6│  （无后端时可独立工作在本地模式）
                    └────────┬─────────┘
                             │ HTTPS /api/v1 (Bearer, Keychain)
                    ┌────────┴─────────┐
                    │  Backend (FastAPI + Celery)   │  Postgres 16 + pgvector
                    │  api / adapters / ingestion / │  Redis (broker)
                    │  normalization / dedup /       │
                    │  enrichment / search /         │
                    │  intelligence / scheduler      │
                    └────────┬─────────┘
                             │ 入站邮件 JSON (HTTP POST)
                    ┌────────┴─────────┐
                    │  EmailWorker (Python)         │  Cloudflare Email Worker
                    │  MIME 解析 + 10 解析器 + 路由  │  仅作入口转发，解析在
                    │  Scholar/PubMed/Scopus/WoS/   │  Python 服务里跑
                    │  CNKI/TOC/IEEE/generic        │
                    └──────────────────┘
```

四部分彼此独立可测：iOS 不依赖后端也能本地读 RSS；Backend 不依赖邮件也能跑 RSS/API 适配器；EmailWorker 只产出结构化 JSON，不直接写库（由 Backend 的 `adapters/email/` 接入）。

## 2. 目录结构

| 路径 | 内容 |
|---|---|
| `iOS/` | XcodeGen 工程（`project.yml`），Swift 6，iOS 26+，零第三方依赖；SwiftData 持久化；App + Widget + Share Extension + 单元测试 |
| `Backend/` | FastAPI 服务：`api/`（入口与路由）、`adapters/`（各来源适配器）、`ingestion/`（轮询）、`normalization/`、`deduplication/`、`enrichment/`、`search/`、`intelligence/`（相关度/分类/日报）、`scheduler/`（Celery）、`notifications/`（APNs 占位）、`seeds/`（演示导入，默认 dry-run，不预置订阅）、`tests/` |
| `EmailWorker/` | 邮件入站处理：`mime.py`、`router.py`、`parsers/`（10 个解析器）、`worker.py`、`cloudflare_worker.js`、`forwarder.py`、`manual_import.py`、`corrections.py`、`samples/`（11 封自造样本）、`tests/` |
| `Infrastructure/` | `init.sql`（Postgres 初始化：pgvector、表、FTS trigger）、`.env.example`（仅占位）、`README.md`（部署说明） |
| `docker-compose.yml` | postgres + redis + api + worker 四服务 |
| `Documentation/` | 本目录：架构、API、邮件入站、路线图、已知限制 |
| `ACCEPTANCE.md` | 14 项验收清单逐项状态（唯一事实来源） |

## 3. 核心实体（Backend/models.py）

**Paper 是核心实体**，RSS / 邮件 / 各学术 API 都只是发现途径。

- `Paper`：标题、摘要、DOI（唯一）、PMID、arXiv ID、期刊名（去规范化）、发表日期、URL、PDF URL、关键词命中、相关度分数、embedding（生产用 pgvector，SQLite 测试用 JSON fallback）、FTS 向量
- `PaperVersion`：预印本 vs 正式版**关联、不合并、不删除**（`paper_id + version_kind + identifier` 唯一）
- `PaperIdentifier`：DOI / PMID / PMCID / arXiv / OpenAlex 多标识（`scheme + value` 唯一）
- `PaperSource`：每条发现路径一条记录（RSS 源、API、邮件）
- `Subscription` / `SubscriptionSource`：订阅与其来源（RSS URL、期刊、关键词、作者；`subscription_id + source_type + source_id` 唯一）
- `Journal`（优先级 tier：1 每日 / 2 隔日 / 3 仅关键词命中）、`ResearchInterest`（关键词 + 簇 + 权重）
- `EmailMessage`（仅元数据，解析在 EmailWorker）、`IngestionEvent`、`SyncState`（游标，如 `crossref:last_cursor`）、`FeedHealth`（`FeedItem` 已于 2026-11-30 删除：除建表外零引用，入库直接写 `Paper` 行）
- `ReadingState`（已读/星标/进度）、`Bookmark`、`Annotation`、`PDFAsset`（仅开放获取来源，**绝不绕付费墙**）
- `Digest`：`date`、`title`、`body_markdown`、`paper_ids`（JSON）、`top_n`（默认 3，前 3 篇完整深讲）

## 4. 数据流

1. **发现**：RSS/Atom/JSON Feed（`adapters/rss/`）、PubMed、arXiv、bioRxiv/medRxiv、Crossref、OpenAlex、Europe PMC、Semantic Scholar、OSF（`adapters/*`）；邮件提醒经 EmailWorker 解析后进入（`adapters/email/` 薄接口）。
2. **归一化**：`normalization/normalize.py` 把各源 RawItem 转为统一 Paper 字段；`ingestion/dedup_preprocess.py` 做入库前去重。
3. **去重**：`deduplication/dedup.py` —— DOI / PMID / arXiv ID 精确去重 + 标题相似度（rapidfuzz）；跨来源同一工作以 `PaperVersion` 关联。
4. **富化**：`enrichment/enrich.py` 用 Crossref / OpenAlex 补全元数据。
5. **评分与日报**：`intelligence/relevance.py`（关键词簇加权相关度）、`classification.py`、`digest.py`（默认每天 08:30，`scheduler/tasks.py:generate_daily_digest`；周一窗口 72 小时、其余 24 小时）。日报取数已接线（A 组 2026-11-30）：从库内论文取数并持久化 `Digest` 行，空库出空日报；日报篇数由实际拉到数决定，无上下限（`DIGEST_SIZE = (8, 12)` 已删，见 `Documentation/known-limitations.md` §4b）。
6. **检索**：`search/search.py` —— Postgres FTS + pgvector 语义检索（无 embedding 时回落 FTS）。
7. **推送**：`notifications/apns.py` 目前是占位，调用即抛 `APNsNotConfigured`；需 Apple 开发者账号的 .p8 密钥后才实现。

## 5. 调度（Celery beat，Asia/Shanghai）

| 任务 | 节奏 | 说明 |
|---|---|---|
| `generate_daily_digest` | 每天 08:30（默认） | 日报；周一补周末 72 小时 |
| `poll_tier1` | 每小时 | 只轮询用户自己启用的 `SubscriptionSource`（2026-11-30 真机反馈轮已清掉内置 `TIER1_JOURNALS` 前 8 名；空库不拉取、不写库）；**Crossref 每期预算 6–8 查询、间隔 2–3 秒，遇 429 指数退避后改 PubMed / Europe PMC** |
| `poll_tier2` | （按需触发） | PubMed + Europe PMC 查询（无默认查询，不传查询即不拉取） |
| `check_feed_health` | 按需 | 对单个 URL 做健康检查（见 `adapters/rss/health.py`） |

OpenAlex 共享额度不稳，**不作主源**。Scopus / WoS 需机构授权，未验证。CNKI 无公开接口，不写假接口。

## 6. 关键规则（不可违反）

- 不爬 Google Scholar 网页；不绕付费墙；PDF 只存开放获取来源。
- 不编造论文、DOI、API Key；拿不到全文如实标注哪些方法细节未核实。
- AI 摘要必须区分“基于摘要”与“基于全文”，保留原文依据。
- Crossref 预算与退避规则见上；OpenAlex 不作主源。
- 预印本与正式版关联、不合并、不删除。
- 邮件解析实现在 `EmailWorker/`，Backend 的 `adapters/email/` 只有薄接口占位。
- API Key 一律不进代码与 git，只走环境变量 / Secure Vault。
