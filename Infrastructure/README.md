# Infrastructure — 部署与配置

> 状态：`docker-compose.yml` 在项目根目录；本目录只有 `init.sql`、`.env.example` 与本文件。**`docker compose up` 尚未跑过（联调机无 docker），首次部署须按 §2 逐项核对。**

## 1. 文件

| 文件 | 用途 |
|---|---|
| `init.sql` | Postgres 首次启动时自动执行（挂载为 `/docker-entrypoint-initdb.d/init.sql`）：建库、启用 `pgvector` 扩展、建表占位、FTS trigger。注意：SQLAlchemy 模型（`Backend/models.py`）是建表的另一来源，`init_db()` 也会 `create_all`；两者不要重复建表，以 `models.py` 为准、init.sql 为准入门槛。 |
| `.env.example` | **仅占位，无真实值**。复制为 `.env` 后填写（见 §3）。真实 Key 绝不进 git。 |
| `README.md` | 本文件。 |

## 2. 部署步骤（首次）

```bash
cd ~/workspace/scholarfeed
cp Infrastructure/.env.example Infrastructure/.env   # 填好 POSTGRES_PASSWORD 等占位
docker compose up --build
# 服务：postgres :5432、redis :6379、api :8000、worker（Celery + beat）
curl http://localhost:8000/health        # 应返回 {"status": "ok", "service": "scholarfeed-api"}
curl http://localhost:8000/api/v1/health # 同上（/api/v1 前缀）
```

核对清单：

1. `postgres` 健康检查通过（`pg_isready`），`init.sql` 无报错；`api` 健康检查通过（`GET /health`）。
2. `worker` 日志出现 Celery beat 的 `daily-digest-0830`（08:30 Asia/Shanghai）与 `poll-tier1-hourly` 任务注册。
3. 种子导入（需 Postgres 就绪后，不带 `--dry-run`）：
   ```bash
   cd Backend
   python seeds/seed_from_opml.py --opml ../../literature-subscriptions/feedflow-audit/FeedFlow_Usable_v2.opml
   python seeds/seed_journals_keywords.py
   ```
   dry-run 已验证的计数：OPML 367 条（6 分类）、期刊 280、关键词 520；入库后核对 `subscription_sources` 行数是否为 367。
4. 首次跑通后，在 `ACCEPTANCE.md` 里把相应项的状态从“未通过”改为实测结果，不要只改本文件。

## 3. 配置项（`.env`，全部来自 `.env.example`）

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` / `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Postgres 连接；默认库名 `scholarfeed`。**生产密码必须改掉 `CHANGE_ME`** |
| `REDIS_URL` / `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Redis；默认 `redis://localhost:6379/0`（broker）与 `/1`（结果） |
| `CROSSREF_MAILTO` | Crossref 礼貌池联系邮箱（无 Key，只填邮箱；空则走匿名池） |
| `SEMANTIC_SCHOLAR_API_KEY` / `OSF_TOKEN` / `IEEE_API_KEY` / `ELSEVIER_API_KEY` | 可选；留空表示不用。IEEE / Elsevier 尚未验证（NEEDS_AUTH），填了 Key 也要先跑真实调用验证 |
| `APNS_KEY_ID` / `APNS_TEAM_ID` / `APNS_BUNDLE_ID` / `APNS_KEY_PATH` | APNs 推送；**目前全部未配置**，`Backend/notifications/apns.py` 为占位，调用即抛错 |

## 4. 部署注意事项

- **不要把 8000 端口直接暴露到公网**：API 路由目前无鉴权（单用户本地部署假设），生产前必须加鉴权（预留 Bearer token，见 `Documentation/api.md` §1）。
- **不要在代码或 `.env` 里提交真实 Key**：`.env` 不进 git；Key 优先走 Secure Vault / 环境变量注入。
- Crossref 预算：每期最多 6–8 查询、间隔 2–3 秒，遇 429 指数退避后改 PubMed / Europe PMC；不要调大并发硬重试。
- OpenAlex 共享额度不稳，不作主源。
- 备份：Postgres 数据卷为 `pgdata`（docker volume）；换机部署前先 `pg_dump`。
- 时区：Celery beat 用 `Asia/Shanghai`；日报 08:30 生成，周一窗口 72 小时。
