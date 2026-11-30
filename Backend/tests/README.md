# Backend 测试说明

## 怎么跑

```bash
# 唯一推荐：在项目根目录用 run_tests.sh（首次自动建 ./.venv 并装依赖）
cd ~/workspace/scholarfeed
./run_tests.sh                        # 全量：Backend + EmailWorker
./run_tests.sh Backend/tests/ -q      # 只跑 Backend；参数直通 pytest
```

不要直接跑 `python3 -m pytest`：pytest 是 pip `--user` 装的，系统 Python 找不到它（还会缺 fastapi）。`run_tests.sh` 会优先复用已有的 `./.venv`，否则新建一个装 `Backend/requirements.txt`；不写死任何个人路径。

## 2026-11-30 D 组收尾重跑结果

| 命令 | 结果 |
|---|---|
| `./run_tests.sh`（全新 `./.venv` 从零建） | **133 passed**（Backend 106 + EmailWorker 27，1 个 StarletteDeprecationWarning） |
| `python -m py_compile $(find Backend EmailWorker -name '*.py')` | 全部通过，无语法错误 |

## 测试文件一览（Backend/tests/，共 18 个 + conftest.py）

| 文件 | 覆盖内容 |
|---|---|
| `conftest.py` | 仅把 `Backend/` 加入 `sys.path`，无 fixture |
| `test_opml.py` | OPML 解析：分类、条目、去重计数 |
| `test_rss_parse.py` | RSS/Atom/JSON Feed 解析与识别 |
| `test_rss_journal.py` | RSS 期刊名判定 |
| `test_feed_health.py` | Feed 健康检查的状态判定 |
| `test_feed_health_api.py` | 健康检查的适配器路由 |
| `test_doi_dedup.py` | DOI 去重 |
| `test_title_similarity.py` | 标题相似度去重 |
| `test_normalize_relevance.py` | 归一化与相关度评分 |
| `test_crossref_backoff.py` | Crossref 429 退避 |
| `test_arxiv_retry.py` | arXiv 重试与 id_list 取数 |
| `test_biorxiv_filter.py` | bioRxiv 主题过滤 |
| `test_pubmed_date.py` | PubMed 日期精度 |
| `test_topic_filter.py` | 主题词过滤（含可信源与不规则复数） |
| `test_classification_mechanism.py` | 分类机制：无内置簇、数据驱动、词边界 |
| `test_trusted_source_ranking.py` | 可信源、`effective_date`、`rank_papers` |
| `test_wiring.py` | A 组接线回归：feeds / OPML 导入导出 / health / search / 日报持久化 |
| `test_b_group_contract.py` | B 组契约回归：订阅 UUID 映射、404、摘要端点 |
| `test_db_init.py` | D 组建表回归：首次 DB 请求建表一次 |

## 覆盖缺口（诚实标注）

- **没有覆盖真实网络**：全部测试用本地样本/假数据；适配器的真实调用、Postgres 下的启动、Celery beat 均未测试。
- **没有覆盖种子入库**：种子脚本只测过 dry-run。
- **iOS 测试未跑**：`iOS/Tests/ScholarFeedTests.swift` 需在 Mac 上 `⌘U` 跑。
