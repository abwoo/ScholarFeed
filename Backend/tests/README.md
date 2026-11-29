# Backend 测试说明

## 怎么跑

```bash
# 推荐：在项目根目录跑（与 EmailWorker 的跑法一致）
cd ~/workspace/scholarfeed
python -m pytest Backend/tests/ -q
python -m pytest EmailWorker/tests/ -q

# 或在 Backend/ 目录内跑（conftest.py 会把 Backend/ 加进 sys.path）
cd ~/workspace/scholarfeed/Backend
python -m pytest tests/ -q
```

需要先装依赖：`pip install -r Backend/requirements.txt`（含 `pytest`）。系统 Python 若无 pytest，可建 venv 再装（联调 D 即用 `/tmp/sf-venv` 这样跑）。

## 2026-11-30 联调重跑结果

| 命令 | 结果 |
|---|---|
| `python -m pytest Backend/tests/ -q`（项目根） | **29 passed**（7 个测试文件，29 个测试函数） |
| `python -m pytest EmailWorker/tests/ -q`（项目根） | **27 passed**（14 个测试文件，27 个测试函数） |
| `python -m py_compile $(find Backend EmailWorker -name '*.py')` | 全部通过，无语法错误 |

## 测试文件一览（Backend/tests/，共 7 个 + conftest.py）

| 文件 | 覆盖内容 |
|---|---|
| `conftest.py` | 仅把 `Backend/` 加入 `sys.path`，无 fixture |
| `test_opml.py` | OPML 解析：分类、条目、去重计数 |
| `test_rss_parse.py` | RSS/Atom/JSON Feed 解析与识别 |
| `test_feed_health.py` | Feed 健康检查的状态判定 |
| `test_doi_dedup.py` | DOI 去重 |
| `test_title_similarity.py` | 标题相似度去重 |
| `test_normalize_relevance.py` | 归一化与相关度评分 |
| `test_crossref_backoff.py` | Crossref 429 退避 |

## 覆盖缺口（诚实标注）

- **没有覆盖 API 路由**：`api/routers/*.py` 无测试；联调 D 的契约改动（`/api/v1` 双挂、Paper 字符串 id、digest 结构化列表）是用 SQLite TestClient 手工冒烟验证的，未写成 pytest 用例——二期应补 `tests/test_api_contract.py`。
- **没有覆盖真实网络**：全部测试用本地样本/假数据；适配器的真实调用、Postgres 下的启动、Celery beat 均未测试。
- **没有覆盖种子入库**：种子脚本只测过 dry-run。
