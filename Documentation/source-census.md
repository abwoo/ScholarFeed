# ScholarFeed 订阅源普查（2026-11-30）

> 全量普查：仓库里出现过的所有订阅源地址逐一实测。只用免费公开源；
> 本文档只记录源地址与实测状态，不含任何个人订阅清单。

普查日期：2026-11-30。方法：RSS/Atom 地址走
`Backend/adapters/rss/health.py:check_feed`；API 源走各适配器的
`health_check`（经 `check_source_health` 分发）。两者不可互换——
`check_feed` 对 JSON API 端点会误判（见 `validation-eeg-bci.md` §4），
API 源的健康只以 `health_check` 为准。

执行方式：每个源在独立子进程里跑，硬超时 90 秒，结果逐条落盘。
第一轮单进程跑法曾在某个未识别源上卡住 10 分钟以上、无增量输出，
已放弃；第二轮（本表数字）34 个源全部在 72 秒内跑完，无超时项。

## 1. 汇总

| 类别 | 数量 |
|---|---|
| 实测源总数 | 34（RSS/Atom 25 + API 9） |
| ok | 19（RSS 13 + API 6） |
| empty（HTTP 200 但 0 项） | 6（全部是 arXiv RSS） |
| rate_limited（403 / 429，被拦或被限流） | 5 |
| error | 4 |
| 其中 HTTP 404 | 3 |
| 其中 HTTP 403 | 2（都计为 rate_limited） |
| 其中 HTTP 429 | 3（都计为 rate_limited） |
| 其中读超时（无 HTTP 状态） | 1（Europe PMC REST） |

另有 4 个源未实测、不计入死活：IEEE Xplore、ScienceDirect /
Scopus、Research Square、SSRN——无公开免认证接口，适配器未注册，
见 `Backend/adapters/ieee_sciencedirect_researchsquare_ssrn/README.md`
（NEEDS_AUTH）。另有 1 个经济轮提到的 AEA AER 猜测地址因从未记录
完整 URL，无法复测，不计入。

## 2. RSS/Atom 源（25 个，`check_feed`）

| 源 | 地址 | 结果 | HTTP | 项数 | 最新 |
|---|---|---|---|---|---|
| Nature 主刊 | `www.nature.com/nature.rss` | ok | 200 | 75 | 2026-11-27 |
| Science | `www.science.org/action/showFeed?type=etoc&feed=rss&jc=science` | ok | 200 | 36 | 2026-11-26 |
| bioRxiv RSS | `www.biorxiv.org/rss` | rate_limited | 429 | 0 | — |
| PNAS | `www.pnas.org/action/showFeed?jc=pnas&type=etoc&feed=rss` | ok | 200 | 111 | 2026-11-24 |
| Science Advances | `www.science.org/action/showFeed?type=etoc&feed=rss&jc=sciadv` | ok | 200 | 86 | 2026-11-27 |
| eLife | `observer.elifesciences.org/report/latest-articles` | ok | 200 | 100 | 2026-11-27 |
| Nature Medicine | `www.nature.com/nm.rss` | ok | 200 | 8 | 2026-11-27 |
| Nature Machine Intelligence | `www.nature.com/natmachintell.rss` | ok | 200 | 8 | 2026-11-27 |
| Nature Neuroscience | `www.nature.com/neuro.rss` | ok | 200 | 8 | 2026-11-27 |
| Nature Neuroscience 主题 | `www.nature.com/subjects/neuroscience.rss` | ok | 200 | 30 | 2026-11-29 |
| Nature Neuroscience（旧） | `www.nature.com/nneuro.rss` | **error（DEPRECATED）** | **404** | 0 | — |
| NBER Working Papers | `www.nber.org/rss/new.xml`（301 跳转至 `back.nber.org/rss/new.xml`） | ok | 200 | 25 | 无日期 |
| NBER（跳转目标） | `back.nber.org/rss/new.xml` | ok | 200 | 25 | 无日期 |
| Journal of Neural Engineering | `iopscience.iop.org/journal/rss/1741-2552` | ok | 200 | 10 | 2026-11-27 |
| arXiv RSS cs.AI | `rss.arxiv.org/rss/cs.AI` | empty | 200 | 0 | — |
| arXiv RSS cs.LG | `rss.arxiv.org/rss/cs.LG` | empty | 200 | 0 | — |
| arXiv RSS q-bio.NC | `rss.arxiv.org/rss/q-bio.NC` | empty | 200 | 0 | — |
| arXiv RSS physics.med-ph | `rss.arxiv.org/rss/physics.med-ph` | empty | 200 | 0 | — |
| arXiv RSS econ.EM | `rss.arxiv.org/rss/econ.EM` | empty | 200 | 0 | — |
| arXiv RSS math.OC | `rss.arxiv.org/rss/math.OC` | empty | 200 | 0 | — |
| Science 新闻 RSS | `www.science.org/rss/news_current.xml` | ok | 200 | 10 | 无日期 |
| RePEc NEP（猜测地址） | `ideas.repec.org/n/nep-all.rss` | **error（DEPRECATED）** | **404** | 0 | — |
| AMS 期刊 RSS（猜测地址） | `www.ams.org/journals/rss` | rate_limited | 403 | 0 | — |
| Oxford QJE RSS（猜测地址） | `academic.oup.com/rss/site_5311/3103.xml` | **error（DEPRECATED）** | **404** | 0 | — |
| Europe PMC search RSS | `europepmc.org/searchrss?query=EEG&mode=rss` | rate_limited | 403 | 0 | — |

地址出处：`Backend/seeds/seed_demo.py`（Nature、Science、bioRxiv）、
`iOS/Core/SampleData.swift`（PNAS、Science Advances、eLife、Nature
Medicine、Nature Machine Intelligence）、
`iOS/Tests/ScholarFeedTests.swift`（`neuro.rss`、eLife）、
`Backend/ingestion/scheduler.py`（NBER，TRUSTED_RSS_SOURCES）、
`Backend/adapters/arxiv/arxiv_adapter.py:fetch_rss`（arXiv RSS，按分类
构造地址）、三轮验证报告（其余）。

## 3. API 源（9 个，各适配器 `health_check`）

| 源 | 探活方式 | 结果 | HTTP |
|---|---|---|---|
| arXiv API | 小查询 `all:electron` | ok | 200 |
| PubMed E-utilities | `einfo.fcgi?db=pubmed` | ok | 200 |
| bioRxiv API | `api.biorxiv.org/details/biorxiv/2026-01-01/2026-01-02/0/json` | ok | 200 |
| medRxiv API | `api.medrxiv.org/details/medrxiv/2026-01-01/2026-01-02/0/json` | ok | 200 |
| Crossref | `api.crossref.org/works?rows=1` | ok | 200 |
| OpenAlex | `api.openalex.org/works?per-page=1` | rate_limited | 429 |
| Europe PMC REST | `ebi.ac.uk/europepmc/webservices/rest/search?query=EEG&format=json&pageSize=1` | error（读超时） | — |
| Semantic Scholar | Graph API `paper/search?query=EEG&limit=1` | rate_limited | 429 |
| OSF Preprints | `api.osf.io/v2/preprints/?page[size]=1` | ok | 200 |

## 4. 失效源与替代地址

| 失效源 | 实测 | 处理 |
|---|---|---|
| `nature.com/nneuro.rss` | 404（此前为 303 跳转到登录页、跟随后 404；本次直接 404） | **DEPRECATED**。替代地址 `nature.com/neuro.rss`（8 项，ok）与 `nature.com/subjects/neuroscience.rss`（30 项，ok）均已复测可用。代码里本来就没有这个地址（只在文档里出现，且早已标 DEPRECATED），无需改代码；文档里的标注保留。 |
| `ideas.repec.org/n/nep-all.rss`（RePEc NEP，猜测地址） | 404 | **DEPRECATED**。该地址是经济轮猜测的，从未证实存在过。未找到可用的替代地址，不编造新猜测。经济 / 数学方向靠 arXiv API + NBER RSS（均 ok）。 |
| `academic.oup.com/rss/site_5311/3103.xml`（Oxford QJE，猜测地址） | 404 | **DEPRECATED**。同上，猜测地址，未找到可用替代，不编造。 |

## 5. 不是“已死”的异常（勿误判为失效源）

- **arXiv RSS 6 个分类全部 empty（HTTP 200，0 项）：** 第四轮连续
  复现（EEG/BCI、AI for Science、经济 / 数学、本轮普查）。端点活着，
  但不返回内容。arXiv 方向应走 API（`health_check` ok，本轮 6 次
  API 调用全程稳定），不应依赖 RSS。`fetch_rss` 的文档已注明此点。
- **bioRxiv RSS 429：** 60 秒后重试仍 429。本机共享云端 IP 被限流，
  不是源已死；bioRxiv API（`api.biorxiv.org`）实测 ok，bioRxiv 作
  为来源没有问题，走 API 即可。`seed_demo.py` 里的 bioRxiv RSS
  地址本身是真实存在的公开 feed，不因 transient 429 而换掉。
- **Europe PMC search RSS 403：** Cloudflare 挑战页，本机云端 IP
  被拦；端点存在，403 不代表源已死。REST API 是支持的路径（见下）。
- **Europe PMC REST 读超时：** 两次探活均 30 秒读超时（`The read
  operation timed out`）。此前三轮验证均为 ok，本次是第一次超时。
  判定为“本次从本机网络访问 EBI 超时”，不是端点已死，需换出口网
  络复测后再定。
- **OpenAlex / Semantic Scholar 429：** 本机共享云端 IP 的匿名配额
  耗尽（前两轮已证实，等待 300 秒后重试仍全 429）。缓解方式是
  `mailto` / API Key 或换出口网络（均为可选增强，不作前置条件）。
- **AMS 期刊 RSS 403：** 猜测地址 + 被拦，两点叠加，无法判定该
  地址是否存在；不作 DEPRECATED、不编造替代地址。
- **NBER RSS 无日期：** 25 项 ok，但源本身不带日期
  （`OK_UNDATED`）。排序会系统性低估这类条目，见
  `validation-econ-math.md` §2；不是源失效。
- **Google Scholar / Scopus：** 只出现在 iOS 添加订阅页的官方链
  接（邮件提醒服务的官网入口），不是 RSS/Feed 地址，未计入本次
  普查；Scopus 本身属于 NEEDS_AUTH。

## 6. 代码与文档的改动

本次普查没有发现代码里还留着死链接：`nneuro.rss` 只在文档中出现
且早已标 DEPRECATED；RePEc / QJE / AMS 猜测地址只在验证报告与私
有拉取脚本里出现，不在产品代码里。只做两处小改动：

- `Backend/adapters/arxiv/arxiv_adapter.py:fetch_rss` 的文档注明
  arXiv RSS 常返回 0 项、arXiv 方向优先走 API（代码注释，非行为改动）。
- `Documentation/known-limitations.md` 补上本次普查的新状态
  （bioRxiv RSS 429、Europe PMC REST 超时、arXiv RSS 第四轮 empty）。
