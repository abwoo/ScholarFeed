# 后端全文管线（2026-11-30，第一档能力）

> 代码：`Backend/ingestion/fulltext.py`（管线 + 缓存 + 图表提取）、
> `Backend/api/routers/fulltext.py`（三个端点）、`Backend/models.py`（`FullTextCache` 表）。
> 测试：`Backend/tests/test_fulltext.py`（25 个，全部 mock 网络）。
> 约束：只用免费公开源做默认；不编正文；API Key 不写代码、不进聊天。

## 1. 优先级（先命中先赢）

| 优先级 | 来源 | 实现 | 说明 |
|---|---|---|---|
| (a) | RSS 自带的 `content:encoded` | 调用方传入（`rss_content=` 参数，或 `RawItem.extra["content_encoded"]` / dict 的同名字段）；RSS 解析器（`adapters/rss/parser.py`）已把 `content:encoded` 存进 `extra["content_encoded"]`，不再丢弃 | 零网络请求；正文 ≥100 字才算命中。注意：Paper 行上没有存这份正文，入库后再次请求时 (a) 已不可用，只能走缓存或 (b)–(e) |
| (b) | arXiv HTML | `GET https://export.arxiv.org/html/<id>`，20 秒超时；标准库 `html.parser` 提正文，正文 ≥200 字才算命中 | 只用于 arXiv 论文；HTML 原文保留下来供图表提取 |
| (c) | Europe PMC / PMC 全文 | 免费 REST API，无 Key：先按 DOI（无 DOI 按 PMID）检索取 PMCID，仅 `isOpenAccess=Y` 才继续；再取 `…/rest/PMC<id>/fullTextXML`，标准库 `ElementTree` 提 `<body>` 下的标题与段落 | 非开放获取直接跳过并记原因，不绕付费墙；PMCID 自带 `PMC` 前缀，拼 URL 时不重复加 |
| (d) | 开放 PDF | 复用 `ingestion/pdf_assets.py` 下载，再提文字 | **当前是休眠步骤**：`Backend/requirements.txt` 里没有 pypdf / pdfminer / PyMuPDF 这类 PDF 提文字库，且本次刻意不引入重依赖。无库时该步只记一条原因就跳过，不报错、不编正文；环境里装了 pypdf 或 pdfminer 才会真的跑 |
| (e) | Exa contents 兜底 | 调用 `plugins/exa.py` 的 `get_contents`，只传原文 URL（`paper.url`，无 URL 时用 `pdf_url`） | PDF 正文实际就走这一路（因为 (d) 无库提不出 PDF 文字）。无 Key 时 `PluginNotConnectedError` 直接抛到 API，返回 HTTP 502 + 中文原因，明确提示去 设置 → 插件 → Exa 接 Key |

全部来源都失败时，返回 `status="abstract_only"`、`text=None`、`reason` 为各步中文原因 + “仅显示摘要”——调用方只显示摘要，绝不把摘要冒充全文。

## 2. Exa 在哪几个调用点真的被调用了

生产代码里只有一个 Exa 调用点：`ingestion/fulltext.py` 的 `_fetch_via_exa`，
它调 `plugins/exa.get_contents([url])`。它在两种情况下到达：

1. `GET /papers/{id}/full-text` 缓存未命中、(a)–(d) 全部失败时；
2. `POST /papers/{id}/fetch-full-text` 强制重拉、(a)–(d) 全部失败时。

另有两处“不调用”的硬性保证（测试钉死）：(a)–(d) 任一步成功后不再调 Exa；
`allow_exa=false` 时绝不调 Exa。`GET /papers/{id}/figures` 也不走 Exa——Exa
只返回纯文本，永远产不出图表，走它只会把“没有图”变成 502。

## 3. 缓存（`FullTextCache` 表，每篇一行，`paper_id` 唯一）

- 只缓存成功取到的全文；`abstract_only` 的结果不存（论文以后可能开放全文，下次请求要能拿到）。
- 新鲜度：`fetched_at` + TTL，默认 7 天，环境变量 `SCHOLARFEED_FULLTEXT_TTL_DAYS` 可配（小于 1 时按 1 天计，非法值回落 7 天）。
- 命中：直接返回，不碰网络（`from_cache=true`）；过期：忽略旧行，下次成功抓取时覆盖。
- 行里除正文外还存来源 HTML（arXiv HTML、RSS 正文）和已提好的图表列表，
  `GET /figures` 因此通常零网络请求。

## 4. 图表提取（共用函数 `extract_figures`，标准库 `html.parser`）

`extract_figures(html, base_url="")` 返回 `[{type: "image" | "table", caption, url}]`，
按文档顺序、按 URL 去重。`<figure>` 里的图用 `<figcaption>` 作说明（优先于 `alt`），
独立 `<img>` 用 `alt`，`<table>` 用 `<caption>`、无图片 URL（`url=None`）。
相对地址按 HTML 来源地址（arXiv HTML 地址，不是论文页地址）解析成绝对地址。

只有 HTML 全文能出图表：PDF 的图提不到、Exa 纯文本没有图，这两种情况
`GET /figures` 返回空列表 + 中文说明，不编图表。

## 5. API（裸路由与 `/api/v1` 双挂，与 papers 路由同一前缀）

| 端点 | 行为 |
|---|---|
| `GET /papers/{id}/full-text` | 缓存命中直接返回；未命中按优先级拉一次并缓存。`{id}` 接受 DOI（含 `/`）或整数 db id |
| `POST /papers/{id}/fetch-full-text` | 强制重拉（忽略并覆盖缓存）；body `{"allow_exa": true}`，默认允许 Exa，`false` 则跳过 Exa |
| `GET /papers/{id}/figures` | 从缓存/新拉的 HTML 里提图表；无 HTML 全文时空列表 + 中文说明 |

返回体（全文）：`{paper_id, db_id, status: full_text \| abstract_only, source, text, text_chars, has_html, figures_count, reason, from_cache, fetched_at}`。
`abstract_only` 时 `text` 为 `null`。失败语义：未知论文 404；Exa 未接 Key 时 502
（detail 为中文原因 + 设置 → 插件 → Exa 提示）；上游单步超时/4xx/5xx 只记进 `reason`，
不抛 5xx（Exa 未连接除外）。每步网络请求 20 秒超时（Exa 自身 30 秒）。

## 6. 未做成的事

- **PDF 本地提文字**：因 `requirements.txt` 无 PDF 提文字库而未做，PDF 正文改走 Exa
  兜底（见 §1(d)）。要启用本地 PDF 提文字，需往 requirements 加 `pypdf` 之类
  的库——管线里 `_fetch_open_pdf` 已写好该分支，装库即生效，无需改调用方。
- **Europe PMC 全文里的图**：`fullTextXML` 是 JATS XML 不是 HTML，`<fig>` 的配图
  地址解析不可靠，本轮不提，只提 arXiv HTML 与 RSS 正文里的图。
- **RSS `content:encoded` 的持久化**：只在解析时进 `RawItem.extra`，未落到 Paper 行；
  入库后再次请求只能靠缓存或 (b)–(e)。要让它长期可用，需给 Paper 加列并改入库写路径。
- **真实网络验证未做**：测试全部 mock；arXiv HTML / Europe PMC / Exa 的真实
  返回尚未在线上跑过，部署后应用真实论文各跑一次三端点复核。
