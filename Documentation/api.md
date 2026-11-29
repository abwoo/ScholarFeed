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
- `GET /papers/{paper_id}` 与 `GET /api/v1/papers/{paper_id}` 接受两种形式：DOI（先精确匹配；含 `/` 的 DOI 可直接放在路径里，路由用 `:path` 转换器）或纯数字数据库 id；都查不到时返回 `{"error": "not found"}`（200 状态码下的业务错误体，历史行为，暂不改）。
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
| `GET /api/v1/feeds/` | 占位：返回 `{"feeds": [], "note": "…"}`，订阅源列表尚未从 `SubscriptionSource` 接线 |
| `POST /api/v1/feeds/opml/import`（body 为 OPML 文本） | 已通：返回真实解析计数 `{categories, feeds, unique_urls, category_names, entries}` |
| `GET /api/v1/feeds/opml/export` | 已通但目前导出空订阅（`export_opml([])`），待接数据库 |
| `GET /api/v1/search/?q=&mode=&limit=` | **未接库**：只返回 `{query, mode, limit, fts_query, results: []}`，`results` 恒为空；FTS 查询串生成已实现（`search/search.py`） |
| `GET /api/v1/subscriptions/?user_id=` | 已通但为**后端形状**：`[{id: int, name, kind, enabled, sources: [{type, id}]}]`，与 iOS `Subscription`（UUID id、feedURL 等）**不匹配**，二期需做映射层或 DTO |
| `POST /api/v1/subscriptions/?name=&kind=&user_id=` | 已通：建订阅并返回 `{id, name, kind}` |
| `GET /api/v1/health` | 已通：`{"status": "ok", "service": "scholarfeed-api"}` |
| `GET /api/v1/health/feeds` | 占位：`{"feeds": [], "note": "…"}`，由定时健康检查填充 |

## 5. 联调验证记录（2026-11-30，本机 Linux，SQLite TestClient）

- 应用可真实启动：`from api.main import app` + `TestClient`，`GET /`、`GET /health` 200。
- 契约回归：插 1 篇 Paper（DOI `10.1234/test.5678`）+ 1 篇 Digest 后，`/api/v1/papers/` 200 且 `id` 为字符串 DOI；按 DOI（含 `/`，未编码）200、按数据库 id `1` 200、不存在的 id 返回 `{"error": "not found"}`；`/api/v1/digests/today` 200，`papers` 长度 1，`deep_dive_paper_ids` 为 `["10.1234/test.5678"]`，`date` 为 `2026-11-30`；裸路由 `/papers/`、`/digests/1` 仍 200；`/api/v1/papers/` 出现在 `/openapi.json` 路径表中。
- 未验证：Postgres 下的真实启动（本机无 docker）、uvicorn 独立进程启动、真实网络下的适配器调用。
