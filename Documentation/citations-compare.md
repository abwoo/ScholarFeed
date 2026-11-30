# 引用链与跨篇对比（第二档，2026-11-30）

## 引用链

- 入口：Reader → 图表区之后 → “引用”区，分“参考文献 / 被引”两栏。
- 后端：`GET /papers/{id}/references`、`GET /papers/{id}/cited_by`（`Backend/api/routers/citations.py`，注册在 `papers` 路由之前，避免 `/{paper_id:path}` 吞掉）。
- 数据源：Crossref 的 `reference` 列表优先，OpenAlex `referenced_works` 分批解析兜底；被引用走 OpenAlex `cited_by_api_url`。OpenAlex id 取自 `PaperIdentifier(scheme="openalex")`。
- 失败语义：无 DOI 且无 OpenAlex id → `status="not_verified"`（未核实）；上游失败 → `status="source_unavailable"` + 中文原因，绝不编引用、绝不用空列表冒充“没有引用”。
- OpenAlex 429：指数退避 2/4/8/16 秒，Retry-After 优先，总等待上限 60 秒。共享 IP 上曾 429，只能优雅降级，不能保证该源在受限 IP 上可用。
- 缓存：成功结果内存 TTL 缓存 7 天（`SCHOLARFEED_CITATIONS_TTL_DAYS`），失败不缓存；后端缓存是进程内存，重启即失。
- iOS 点一篇：先按 DOI 查库（`GET /api/v1/papers/{doi}`），库内有直接进 `ReaderView`，没有留原文链接（doi.org）。
- 局限：Crossref 引用质量取决于出版社是否 deposit 了结构化 reference；只有 unstructured 文本的条目原样保留、不从中解析作者/年份，会出现“标题未知”的行。

## 跨篇对比

- 入口：Library → 收藏 → 点“选择”，选 2–5 篇 → 点“对比”。
- 后端：`POST /ai/compare`（`Backend/api/routers/compare.py`），`paper_ids` 2–5 篇（否则 400，未知论文 404），走既有 `AIClient.complete()` 通用路径。
- 表：列为研究问题、方法、数据、结果、局限五项，行为各篇；每格带出处 quotes，必须逐字出自**本篇**文本，别篇 quote 与编造 quote 一律丢弃，该格写“未提及”；缺格同样写“未提及”。
- 缓存：`comparison_id`（排序后 paper id 的 SHA-256 前 32 位）+ 内存 7 天缓存，同一组重复请求 `from_cache: true`、模型只调一次；iOS `PaperComparisonStore` 按 paper id 组在 UserDefaults 留 7 天缓存。
- 手动触发；后端无任何自动调用。
