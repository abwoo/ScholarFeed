# ScholarFeed API 契约

> 基准：`Backend/api/main.py` + `Backend/api/routers/*.py`（2026-11-30 联调 D 对齐后）。本文是前后端对接的唯一事实来源；代码与本文冲突时以代码为准并同步修正本文。

## 1. 挂载方式：裸路由 + `/api/v1` 双挂

iOS 客户端按 `/api/v1` 契约编写，后端最初只挂裸路由。2026-11-30 联调起，**同一批路由同时挂两遍**：裸路径保留作向后兼容，`/api/v1` 前缀为规范路径。iOS 只用 `/api/v1`。

| 裸路由 | 规范路由（iOS 用） |
|---|---|
| `GET /health`, `GET /health/feeds` | `GET /api/v1/health`, `GET /api/v1/health/feeds` |
| `GET /papers/`, `GET /papers/{id}` | `GET /api/v1/papers/`, `GET /api/v1/papers/{id}` |
| `GET /subscriptions/`, `POST /subscriptions/` | `GET /api/v1/subscriptions/`, `POST /api/v1/subscriptions/` |
| `GET /feeds/`, `POST /feeds/opml/import`, `GET /feeds/opml/export` | 同上加 `/api/v1` 前缀 |
| `GET /search/?q=…` | `GET /api/v1/search/?q=…` |
| `GET /digests/`, `GET /digests/today`, `GET /digests/{id}` | 同上加 `/api/v1` 前缀 |

根：`GET /` → `{"service": "scholarfeed-api", "version": "0.1.0", "docs": "/docs"}`。交互文档：`/docs`（Swagger UI）、`/openapi.json`、`/redoc`。

认证：目前路由**无鉴权**（单用户本地部署假设）；预留方案为 Keychain 中的 Bearer token（iOS `APIClient` 已实现发送逻辑，见 `iOS/Networking/APIClient.swift`）。生产部署前必须加鉴权，不要直接把 8000 端口暴露到公网。

## 2. Paper id 对齐方案（已落地）

**规则：API 序列化的 `Paper.id` 是字符串，DOI 优先，否则为数据库整数 id 的字符串形式。**

```json
{ "id": "10.1038/s41593-024-01234-5", "db_id": 42, "doi": "10.1038/s41593-024-01234-5", ... }
{ "id": "42", "db_id": 42, "doi": null, ... }
```

- 数据库主键仍是整数（`papers.id`），不迁移、不改表。
- `db_id` 字段始终返回整数主键，供服务端侧关联、调试使用。
- `GET /papers/{paper_id}` 与 `GET /api/v1/papers/{paper_id}` 接受两种形式：DOI（先精确匹配；含 `/` 的 DOI 可直接放在路径里，路由用 `:path` 转换器）或纯数字数据库 id；都查不到时返回 HTTP 404 `{"detail": "paper not found"}`（B 组 2026-11-30 由 200 + 业务错误体改为规范 404；iOS `fetchPaper(id:)` 把 404 映射为 `nil`，永不解出假论文）。
- iOS `Paper.id: String`（DOI 优先、否则来源本地 id）与此规则一致，可直接解码。

**字段命名：双发。** 每个 Paper 同时返回 snake_case（数据库列名）与 camelCase（iOS 键名），现有调用方不受影响，iOS 可直接解码：

| 含义 | snake_case | camelCase |
|---|---|---|
| arXiv ID | `arxiv_id` | `arxivId` |
| 期刊名 | `journal_name`（另有 `journal`） | `journalName` |
| 发表日期 | `published_date` | `publishedAt`（另有 `publishedDate`） |
| PDF 链接 | `pdf_url` | `pdfUrl` |
| 相关度 | `relevance_score` | `relevanceScore` |

`publishedAt` 为严格 ISO-8601 带时区（如 `2026-11-20T00:00:00Z`；数据库里无时区的 naive 时间按 UTC 处理并补 `Z`），供 Foundation `.iso8601` 解码。

**作者：** `authors` 为对象数组 `[{"familyName": "Zhang Wei", "givenName": null}]`（iOS `Author` 类型要求对象；后端目前只有姓名字符串，`givenName` 暂为 null）；另有 `author_names: ["Zhang Wei"]` 保留纯字符串列表。

**版本：** `versions` 为 `[{"version": 1, "identifier": "…", "version_label": "…", "url": "…"}]`。

## 3. Digest 端点（已落地：markdown + 结构化列表双返）

`GET /api/v1/digests/today`（最新一篇；尚无日报时 404 `{"detail": "no digest generated yet"}`）与 `GET /api/v1/digests/{id}` 返回同一形状：

```json
{
  "id": 1,
  "date": "2026-11-30",
  "title": "Daily digest 2026-11-30",
  "body_markdown": "# Digest\n- …",
  "papers": [ { "id": "10.1234/test.5678", "db_id": 1, "title": "…", "...": "…" } ],
  "deep_dive_paper_ids": ["10.1234/test.5678"],
  "top_n": 3
}
```

- `body_markdown` 保留：阅读器视图直接渲染。
- `papers`：由 `Digest.paper_ids` 逐条解析出的完整 Paper 对象（与 §2 同一序列化）；`paper_ids` 里找不到的 id 静默跳过。
- `deep_dive_paper_ids`：前 `top_n` 篇的公开字符串 id（iOS `DailyDigest.deepDivePaperIDs`）。
- `date` 为日期字符串 `YYYY-MM-DD`（`Digest.date` 列是 DateTime，序列化时只取日期部分）。
- iOS 侧：`DailyDigest.id` 是 UUID，后端 digest id 是整数；`APIClient` 用 SHA-256（`scholarfeed-digest-<id>`，设 version/variant 位）确定性映射，同一日报恒为同一 UUID。
- `GET /api/v1/digests/`（列表）仍只返回 `[{id, date, title, top_n}]` 摘要，不含论文列表。

## 4. 其余端点现状（诚实标注）

| 端点 | 状态 |
|---|---|
| `GET /api/v1/papers/?limit=&offset=` | 已通：按 `published_date` 倒序分页，空库返回 `[]` |
| `GET /api/v1/papers/{id}` | 查不到时 HTTP 404（见 §2）；查到返回 §2 形状 |
| `GET /api/v1/papers/{id}/summary` | 已通（B 组 2026-11-30）：抽取式摘要，只复用摘要原句，不调 LLM，无摘要时 `has_abstract: false`、各字段为空；查不到的论文 404 |
| `GET /api/v1/feeds/` | 已接库（A 组 2026-11-30）：返回用户真实的 `SubscriptionSource` 列表，空库才返回 `[]`；每条另有 `uuid`（URL 稳定 uuid5，见下） |
| `GET /api/v1/feeds/collections` | 已接库（第 3 组 2026-11-30）：返回持久化的 OPML 分组（`StoredCollection` 行），每组含稳定 `id`（uuid5 of 分组名）、`name`、`sort_order`、`feed_uuids`、`feed_count`；无导入时返回空列表 |
| `POST /api/v1/feeds/opml/import`（body 为 OPML 文本） | 已接库（D 组 2026-11-30）：解析并持久化为 `Subscription` + `SubscriptionSource`，返回真实解析计数 + `imported` / `skipped_existing`（按规范化后 feed URL 对该用户去重）；第 3 组 2026-11-30：分组同时持久化为 `StoredCollection`（按名 upsert），响应附 `collections`（稳定 uuid）与 `collections_stored`；同一 OPML 导两次，订阅数与分组数均不变 |
| `GET /api/v1/feeds/opml/export` | 已接库（A 组 2026-11-30）：导出用户真实订阅的 OPML，空库才导出空文档 |
| `GET /api/v1/search/?q=&mode=&limit=` | 已接库（A 组 2026-11-30）：`mode=fts` 走 Postgres FTS（SQLite 下 LIKE 回退），返回真实结果；`mode=semantic` 明确返回 `semantic_available: false`、不编结果（无 embedding 提供方） |
| `GET /api/v1/subscriptions/?user_id=` | 已通且为 **iOS 形状**（B 组 2026-11-30）：`id` 为稳定 UUID 字符串（`uuid5("scholarfeed:subscription:<db id>")`，同一订阅恒为同一 UUID），另有 `db_id`（整数主键）、`title`、`feedURL`、`sourceType`、`category`；未知 `sourceType` 不编造，缺 `feedURL` 时为 null |
| `POST /api/v1/subscriptions/?name=&kind=&user_id=` | 已通：建订阅并返回 `{id, name, kind}` |
| `GET /api/v1/health` | 已通：`{"status": "ok", "service": "scholarfeed-api"}` |
| `GET /api/v1/health/feeds` | 已接库（A 组 2026-11-30）：返回持久化的 `FeedHealth` 行；尚无检查记录时返回空列表 |

URL 稳定 id（第 3 组 2026-11-30）：`GET /feeds/` 每条的 `uuid` 与 OPML 导入响应每条的 `uuid` 均为 `uuid5(NAMESPACE_URL, "scholarfeed:subscription:url:<规范化后 URL>")`——与 `GET /subscriptions/` 的 `id`（uuid5 of 整数 db id）不同，后者是 B 组契约、保持不变。规范化只做去空白 + scheme/host 小写，path 大小写保留。iOS 用同一推导（`iOS/Core/UUIDv5.swift`，SHA-1 实现）生成本地订阅 id 与分组 id（分组为 `uuid5(NAMESPACE_URL, "scholarfeed:collection:<分组名>")`），两侧无需往返即可对上。

Enrich 入库（第 3 组 2026-11-30；真机反馈轮 2026-11-30 起来源只来自用户订阅或显式参数，`poll_tier1` / `poll_tier2` 不再自带内置查询）：拉取（`poll_sources(db=...)`，celery 的 `poll_tier1` / `poll_tier2` 会传 session）后经 `ingestion/writer.py` 入库：normalize → 有 DOI 且缺期刊/作者/摘要时补全一次（Crossref 优先，空时 OpenAlex 兜底；只填缺失字段，失败静默跳过、不影响入库）→ 按 DOI 去重写 `Paper` 行；补全来源记在 `Paper.enriched_from`（`crossref` / `openalex` / 空）。每批最多 8 次补全调用，不挤占 Crossref 预算。

## 5. 联调验证记录（2026-11-30，本机 Linux，SQLite TestClient；D 组收尾重跑）

- 全量测试：`./run_tests.sh` **190 passed**（Backend 163 + EmailWorker 27），含 A 组接线回归（`test_wiring.py`：feeds / OPML 导出 / health / search / 日报持久化）、B 组契约回归（`test_b_group_contract.py`：UUID 映射、404、摘要端点）、C 组排序回归（`test_trusted_source_ranking.py`）、D 组新增（`test_db_init.py`：首次 DB 请求建表；OPML 导入持久化 + 二次导入跳过）、第 3 组新增（`test_enrich_writer_collections.py`：enrich 补全/静默失败/OpenAlex 兜底、ingest 写库 + DOI 去重、poll_sources 持 db 落库、URL 稳定 uuid5 向量、OPML 两次导入订阅数与分组数不变、collections 端点）与真机反馈轮新增（`test_blank_delivery.py`：OPML 导入、空状态、分组自建/删除、订阅删除、空库日报、无预设定时轮询）。
- 应用可真实启动：`from api.main import app` + `TestClient`，`GET /`、`GET /health` 200。
- 契约回归：插 1 篇 Paper（DOI `10.1234/test.5678`）+ 1 篇 Digest 后，`/api/v1/papers/` 200 且 `id` 为字符串 DOI；按 DOI（含 `/`，未编码）200、按数据库 id `1` 200、不存在的 id 返回 **HTTP 404**；`/api/v1/digests/today` 200，`papers` 长度 1，`deep_dive_paper_ids` 为 `["10.1234/test.5678"]`，`date` 为 `2026-11-30`；裸路由 `/papers/`、`/digests/1` 仍 200；`/api/v1/papers/` 出现在 `/openapi.json` 路径表中。
- 未验证：Postgres 下的真实启动（本机无 docker）、uvicorn 独立进程启动、真实网络下的适配器调用；建表懒加载（`api/deps.py`）只在 SQLite 上测过，未在 Postgres 上跑过。
