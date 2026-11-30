# 剩余适配器真实调用验证（Crossref / OpenAlex / Semantic Scholar / OSF）

> 验证日期：2026-11-30。环境：云端共享出口 IP（与此前 EEG/BCI 切口验证同一网络）。
> 方法：逐个适配器跑真实网络查询，调用的是仓库里的适配器代码本身（非 curl 手工拼装），
> 每次查询的 HTTP 状态、条数、耗时如实记录。结论只写证据支持的：通就是通，限流就是限流。
>
> 约束遵守：只用免费公开源，无付费 / 图书馆 / 学校邮箱 / 商业 API Key；
> 未使用任何个人邮箱或个人数据；`mailto` 未传——项目没有公开联系邮箱，
> 不编造身份，代码只在部署方配置了邮箱时才带 `mailto`。

## 1. 结果总表

| 适配器 | 查询 | HTTP | 返回条数 | 耗时 | 结论 |
|---|---|---|---|---|---|
| Crossref | DOI `10.1038/nature12373`（DOI 补全） | 200 | 1 | 0.69 s | 通 |
| OpenAlex | `search=EEG decoding, per-page=5` | 429 | 0 | 0.34 s | 限流（共享 IP 额度耗尽） |
| Semantic Scholar | `query=EEG decoding, limit=5` | 429 | 0 | 16.73 s | 限流（共享 IP 额度耗尽） |
| OSF | `filter[title,description,tags]=EEG, page[size]=5` | 200 | 5 | 5.42 s | 通 |

## 2. 逐项记录

### 2.1 Crossref — 通（DOI 补全角色不变）

- DOI `10.1038/nature12373` 是真实存在的 Nature 论文（2013 年），事先经
  `api.crossref.org/works/10.1038/nature12373` 返回 200 核实过，不是编造的 DOI。
- 适配器新增 `CrossrefAdapter.fetch_by_doi(doi)`（`Backend/adapters/crossref/crossref_client.py`），
  返回 1 条：标题 “Nanometre-scale thermometry in a living cell”，刊名 Nature，
  作者首位 G. Kucsko，URL `https://doi.org/10.1038/nature12373`。
- 结论保留：Crossref 仍只作 DOI 补全，不作主检索源（连续查询 429 的教训见其模块注释，
  每轮最多 6–8 查、间隔 2.5 s）。本轮只跑了 DOI 查询，未重跑自由文本检索路径。
- 注意：该记录无摘要（Crossref 的 `abstract` 字段为空），`published-print` 只有年月
  （2013-08），解析时以 `published-online` 的完整日期为准。

### 2.2 OpenAlex — 限流（共享 IP 被限，未通）

- 匿名调用立即 429。响应体明说：该请求计入“网络 IP 上所有人共享的免费日额度”，
  额度已用完（$0 remaining），午夜 UTC 重置；建议用自己的免费 Key。
- 响应头：`Retry-After: 62177`（约 17.3 小时）、`X-RateLimit-Remaining: 0`、
  `X-RateLimit-Reset: 62177`。这是日额度耗尽，不是单次抖动、不是查询写错。
- 未带 `mailto`：项目没有公开联系邮箱，不编造身份；`mailto` 只能由部署方配置
  （`OpenAlexAdapter(email=...)` 已支持，传了才会进 polite pool）。`mailto` 能否
  在此 IP 上缓解限流**未验证**——没有可用的邮箱可试。
- 缓解方式（均为可选增强，不作产品前置条件）：部署方配置 `mailto`、申请免费
  OpenAlex API Key、或换出口 IP。OpenAlex 仍不是主源，只作元数据补全的
  best-effort 回退（见 `enrichment/enrich.py`，额度耗尽时返回 `{}` 不崩）。

### 2.3 Semantic Scholar — 限流（共享 IP 被限，未通）

- 匿名调用 429，响应体：“Too Many Requests. Please wait and try again or apply
  for a key for higher rate limits.” 无 `Retry-After` 头。
- 本轮行为：4 次尝试（首试 + 3 次指数退避 2/4/8 s），总耗时 16.73 s，最终抛
  `RateLimitedError`，未崩、未挂起。重试本身未解决问题——额度是按 IP 计的，
  短时间内重跑也不会通。
- 缓解方式（可选增强）：`SEMANTIC_SCHOLAR_API_KEY` 环境变量（代码已支持，
  未配置时不传）、或换出口 IP。

### 2.4 OSF — 通（公开 API，无需 Key）

- `api.osf.io/v2/preprints/?filter[title,description,tags]=EEG&page[size]=5`
  返回 200，5 条，5.42 s，解析成功：标题、摘要、发布日期（`date_published`）、
  链接均正常取到。首条为 “Expectation-management cues attenuate oculomotor
  inhibition induced by visual stimulus transitions”（2026-11-29 发布）。
- 上游小毛病（已记录，未修——是 OSF 返回的数据问题，不是适配器 bug）：
  同一 preprint id（`4jch9_v1`）在一页内出现两次，标题完全相同；`provider`
  属性为 null。适配器按收到的数据原样解析，下游去重（按 DOI/URL）须能
  合并这类重复，见 `Backend/tests/test_adapters_live_validation.py::test_osf_fetch_parses_recorded_response`。
- OSF 记录的 `doi` / `preprint_doi` 字段在本批返回里为空，URL 取自 `links.html`
 （`https://osf.io/...`），去重键应优先用 URL 而非 DOI。

## 3. 本轮代码改动（配合验证做的加固）

| 文件 | 改动 |
|---|---|
| `Backend/adapters/base.py`（新增） | 共享 `USER_AGENT = "ScholarFeed/1.0 (https://github.com/abwoo/ScholarFeed)"`；`RateLimitedError`（限流时的明确错误，带 `source` / `status` / `retry_after`）；`fetch_json_with_backoff()`（429 指数退避 2/4/8 s，`Retry-After` 优先但封顶 60 s，超封顶直接 fail-fast 不重试）；`backoff_delay()` |
| `Backend/adapters/openalex/openalex_client.py` | `_get_json` 改走共享 backoff；`health_check` 把 429 映射为 `status="rate_limited"`（之前一律报 `error`）；合规 UA；`mailto` 仍只在部署方配置 `email` 时才传 |
| `Backend/adapters/semantic_scholar/semantic_scholar_client.py` | 同上（`_get_json` 走共享 backoff；`health_check` 映射 `rate_limited`；合规 UA；`x-api-key` 仍只在配了 `SEMANTIC_SCHOLAR_API_KEY` 时才传） |
| `Backend/adapters/crossref/crossref_client.py` | 新增 `CrossrefAdapter.fetch_by_doi(doi)`：DOI 补全专用，查不到 / 限流 / 断网时返回 `None` 而不抛错 |

### 3.1 验证中抓到的真 bug：无上限的 Retry-After 会挂起整个 run

第一版共享 backoff 照抄了 Crossref 原有的 `backoff_delay`（`Retry-After` 原样采用），
结果 OpenAlex 的 `Retry-After: 62177` 让 live 验证进程直接睡了 17 小时（5 分钟无输出后
手动 kill 才发现）。已修：`Retry-After` 封顶 60 s；超过 60 s 说明上游额度到远期重置点
才恢复，本轮重试无意义，直接抛 `RateLimitedError`（`retry_after` 保留在异常里供调用方看）。
修完后 OpenAlex 一次调用 0.34 s 即明确失败，不再挂起。

遗留注意（未改，有意控制范围）：Crossref 自身的 `backoff_delay`
（`Backend/adapters/crossref/crossref_client.py`）仍是无上限采用 `Retry-After`，
同一类挂起风险还在，只是 Crossref 至今没发过这么大的值；后续如动 Crossref 的退避逻辑
应一并封顶。现有测试 `test_backoff_honours_retry_after`（30 s）不受封顶影响。

## 4. 回归测试（mock 网络，不打真实网络）

新增 `Backend/tests/test_adapters_live_validation.py`，13 个测试；另有录制的真实响应
fixture（已脱敏——均为公开 API 返回的公开论文元数据，无个人信息）：

- `Backend/tests/fixtures/crossref_doi_nature12373.json`（Crossref DOI 原始 message）
- `Backend/tests/fixtures/osf_preprints_eeg.json`（OSF 前 2 条原始记录）

覆盖：Crossref DOI 补全成功 / 404 与限流时返回 `None` 不抛错；共享 backoff
指数 2/4/8 s 与 `Retry-After` 封顶 60 s；429 重试 3 次后抛 `RateLimitedError`
（4 次请求）；远期 `Retry-After` 时 fail-fast（只 1 次请求、0 次 sleep）；
非 429 错误原样透传；OpenAlex / Semantic Scholar 限流时 `fetch` 抛明确错误、
`health_check` 报 `rate_limited`、OpenAlex 补全降级为空 `{}`；OSF 录制响应解析成功。

测试结果：`./run_tests.sh Backend/tests/test_adapters_live_validation.py
Backend/tests/test_crossref_backoff.py` —— 18 passed；全量 `./run_tests.sh` ——
178 passed，0 失败。

## 5. 仍未通 / 仍未验证

| # | 事项 | 原因 |
|---|---|---|
| 1 | OpenAlex 成功路径 | 本机共享 IP 日额度耗尽（429，`Retry-After` 约 17 小时）；需部署方 mailto / 免费 Key / 换出口后重验 |
| 2 | Semantic Scholar 成功路径 | 同上，共享 IP 匿名额度耗尽；需 `SEMANTIC_SCHOLAR_API_KEY` 或换出口后重验 |
| 3 | `mailto` 对 OpenAlex 限流的缓解效果 | 项目无公开联系邮箱，未传 mailto；效果只能在部署方配置后验证 |
| 4 | Crossref 自由文本检索路径 | 本轮只验证了 DOI 补全；全文检索仍沿用旧结论（限 6–8 查、间隔 2.5 s），未重跑 |
| 5 | OSF 重复记录的下游去重 | 上游一页内重复 id 已记录；真实多源入库后的去重核对仍是 `known-limitations.md` §2-3 的未验证项 |
