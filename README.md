# ScholarFeed

Academic Feed Reader：**Reeder 的阅读体验 + Feedly 的订阅能力 + Google Scholar 的学术追踪**。

用户 pamuk，研究方向 EEG / BCI / 神经科学 / 认知科学 / AI。订阅基线：280 种期刊、520 个关键词（8 簇）、FeedFlow OPML v2 367 条（6 分类）。

> 状态：0.1.0，联调收尾 2026-11-30。核心代码已就位、测试已通过、契约已对齐，但**未在 Xcode 编译、未跑过 docker、未在真机验证、未用真实邮件验证**。逐项状态见 [`ACCEPTANCE.md`](ACCEPTANCE.md)，已知限制见 [`Documentation/known-limitations.md`](Documentation/known-limitations.md)。不要把本文当作“已完成”的声明。

## 目录结构

```
scholarfeed/
├── README.md                  # 本文件
├── ACCEPTANCE.md              # 14 项验收清单（逐项状态 + 证据）
├── docker-compose.yml         # postgres + redis + api + worker
├── Documentation/
│   ├── architecture.md        # 架构、实体、数据流、调度、关键规则
│   ├── api.md                 # API 契约（/api/v1、Paper id、digest 结构）
│   ├── mail-to-feed.md        # 邮件提醒 → 论文（EmailWorker）
│   ├── roadmap.md             # 路线图 01–07 逐项进度
│   └── known-limitations.md   # 已知限制与未验证项
├── iOS/                       # XcodeGen 工程，Swift 6，iOS 26+，零第三方依赖
│   ├── project.yml            # xcodegen generate 用
│   ├── App/ Core/ DesignSystem/ Networking/ Persistence/
│   ├── Features/              # Today / Feeds / Library / Reader / Search / AddFeed / Settings
│   ├── Widgets/ Extensions/ShareExtension/ Resources/ Tests/
│   └── README.md              # iOS 侧说明与遗留问题
├── Backend/                   # FastAPI + Celery
│   ├── api/                   # 入口与路由（裸路由 + /api/v1 双挂）
│   ├── adapters/              # RSS / arXiv / PubMed / Crossref / OpenAlex / Europe PMC / …
│   ├── ingestion/ normalization/ deduplication/ enrichment/ search/ intelligence/
│   ├── scheduler/             # Celery：日报 08:30 Asia/Shanghai、Tier 1 轮询
│   ├── notifications/         # APNs（占位，未配置）
│   ├── seeds/                 # OPML / 期刊 / 关键词导入（dry-run 真实计数）
│   ├── tests/                 # pytest 29 个测试 + README
│   └── README.md
├── EmailWorker/               # 邮件入站：MIME 解析 + 10 个解析器 + 路由
│   ├── parsers/ samples/ tests/ cloudflare_worker.js worker.py
│   └── README.md
└── Infrastructure/
    ├── init.sql               # Postgres 初始化（pgvector、FTS）
    ├── .env.example           # 仅占位，无真实值
    └── README.md              # 部署步骤与注意事项
```

## 本地运行

### iOS（需 Mac + Xcode 26）

```bash
cd iOS
xcodegen generate   # 需先 brew install xcodegen
open ScholarFeed.xcodeproj
# ⌘R 运行，⌘U 跑测试（4 组）
```

- 部署目标 iOS 26.0，Swift 6，无第三方依赖；Bundle ID `com.abwoo.scholarfeed`。
- Base URL 为空时工作在**本地 RSS 模式**（可直接导入 `~/workspace/literature-subscriptions/feedflow-audit/FeedFlow_Usable_v2.opml`）；填入后端地址后走 `/api/v1`。
- **未在本机编译验证**（联调机为 Linux，无 swiftc / xcodebuild）；静态检查已做：25 个 Swift 文件括号平衡全通过、3 个 plist 有效、`project.yml` YAML 有效。

### 后端（需 docker；联调机无 docker，未跑过）

```bash
cd ~/workspace/scholarfeed
cp Infrastructure/.env.example Infrastructure/.env   # 只填占位，不写真实 Key
docker compose up --build
# API: http://localhost:8000  健康检查: GET /health  文档: /docs
```

服务：`api`（FastAPI :8000）、`worker`（Celery + beat）、`postgres`（Postgres 16 + pgvector :5432）、`redis`（:6379）。部署细节与核对清单见 `Infrastructure/README.md`。

### 测试命令

```bash
cd ~/workspace/scholarfeed
pip install -r Backend/requirements.txt
python -m pytest Backend/tests/ -q      # 29 passed（2026-11-30 联调重跑）
python -m pytest EmailWorker/tests/ -q  # 27 passed（2026-11-30 联调重跑；必须从项目根跑）
python -m py_compile $(find Backend EmailWorker -name '*.py')  # 全过
```

### 种子导入（dry-run 已验证真实计数）

```bash
cd Backend
python seeds/seed_from_opml.py --dry-run
# OPML: FeedFlow_Usable_v2.opml — categories: 6, feeds: 367, unique_urls: 367
python seeds/seed_journals_keywords.py --dry-run
# journals: 280 unique, keywords: 520 unique
```

去掉 `--dry-run` 即写库（**需 Postgres 就绪后才跑，尚未执行过**）。

## 关键规则

- 不爬 Google Scholar 网页；不绕付费墙；PDF 只存开放获取来源。
- 不编造论文、DOI、API Key；拿不到全文如实标注未核实。
- Crossref 每期最多 6–8 查询、间隔 2–3 秒，遇 429 指数退避；OpenAlex 不作主源。
- Scopus / WoS / CNKI 未验证；IEEE / ScienceDirect / Research Square / SSRN 均为 NEEDS_AUTH。
- 预印本与正式版关联、不合并、不删除。
