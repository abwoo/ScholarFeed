# ScholarFeed Backend — Universal Feed Engine + Academic Engine

Python + FastAPI。Paper 是核心实体；RSS / 邮件 / 各学术 API 只是发现途径。

## 本地运行（Docker，推荐）

```bash
cd ~/workspace/scholarfeed
cp Infrastructure/.env.example Infrastructure/.env   # 只填占位，不写真实 Key
docker compose up --build
# API: http://localhost:8000  健康检查: GET /health  文档: /docs
```

服务：`api`（FastAPI :8000）、`worker`（Celery）、`postgres`（Postgres 16 + pgvector :5432）、`redis`（:6379）。
首次启动自动执行 `Infrastructure/init.sql`（建库、启用 pgvector、建表占位由 Alembic/SQLAlchemy 接管，见下）。

## 本地运行（不用 Docker，只跑测试与种子脚本）

```bash
cd Backend
python3 -m py_compile $(find . -name '*.py')   # 全部 py 文件编译检查
PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest tests/ -v
python3 seeds/seed_from_opml.py --opml ../../literature-subscriptions/feedflow-audit/FeedFlow_Usable_v2.opml --dry-run
python3 seeds/seed_journals_keywords.py --dry-run
```

## 目录

- `api/` FastAPI 入口与路由（papers / subscriptions / feeds / search / digests / health）
- `adapters/` 统一 `SourceAdapter` 协议；每源一个子目录；无公开接口的源明确写 `NEEDS_AUTH`
- `ingestion/` 轮询调度与去重前处理；`normalization/` RawItem -> Paper；`deduplication/` DOI/PMID/arXiv ID 精确 + 标题相似度
- `enrichment/` Crossref/OpenAlex 补全；`search/` Postgres FTS + pgvector；`intelligence/` 相关度/分类/日报/AI 摘要模板
- `scheduler/` Celery 任务（每天 08:30 Asia/Shanghai 生成日报）；`notifications/` APNs 占位
- `seeds/` 从 journals.txt / keywords.txt / FeedFlow OPML 导入（真实解析计数，不硬编码）

## 关键规则（来自 monitor-plan.md）

- Crossref 每期最多 6–8 查询、间隔 2–3 秒、遇 429 指数退避后改用 PubMed / Europe PMC 补，不硬重试。
- OpenAlex 共享额度不稳，不作主源。Scopus / WoS 需机构授权，未验证。CNKI 无公开接口，不写假接口。
- 不爬 Google Scholar 网页，不绕付费墙。AI 摘要必须区分“基于摘要”与“基于全文”，保留原文依据；拿不到全文如实标注未核实。
- 预印本与正式版建立 PaperVersion 关联，不合并删除。
- 邮件解析实现在 EmailWorker/，此处 `adapters/email/` 只有薄接口占位。

## 配置

见 `../Infrastructure/.env.example`。数据库 URL、Redis URL、Celery broker 均由环境变量注入；API Key 一律不进代码与 git。
