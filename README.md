# ScholarFeed

Academic Feed Reader：**Reeder 的阅读体验 + Feedly 的订阅能力 + Google Scholar 的学术追踪**。

> 状态：0.1.0，联调收尾 2026-11-30。核心代码已就位、测试已通过、契约已对齐，但**未在 Xcode 编译、未跑过 docker、未在真机验证、未用真实邮件验证**。逐项状态见 [`ACCEPTANCE.md`](ACCEPTANCE.md)，已知限制见 [`Documentation/known-limitations.md`](Documentation/known-limitations.md)。不要把本文当作“已完成”的声明。

## 跑测试（一条命令）

```bash
./run_tests.sh   # 全量：Backend + EmailWorker；首次运行会自动建 ./.venv 并装依赖
```

不要直接跑 `python3 -m pytest`：pytest 是 pip `--user` 装的，系统 Python 找不到它（还会缺 fastapi）。`run_tests.sh` 会优先复用已有的 `./.venv`，否则新建一个装 `Backend/requirements.txt`；不写死任何个人路径。

## 通用原则

ScholarFeed 是给所有人用的通用产品：**出厂空状态，不预置任何订阅**。不内置任何个人的期刊清单、关键词清单或 OPML 文件；用户首次打开后自行添加订阅（RSS/Atom/JSON Feed、OPML 导入、关键词、作者、数据库提醒），或用 `Backend/seeds/seed_demo.py` 跑 5 条公开演示源做冒烟测试。付费数据库、机构授权、学校邮箱、域名、Apple 开发者账号一律不是前置条件，只做可选增强。

## 验证路线

架构保持通用、默认保持空状态，**以 EEG/BCI 为首个验证切口（validation vertical），验证通过后再扩到全学科**。切口只是验证用的测试集，不是产品默认值：用 EEG/BCI 方向的订阅源跑通订阅、去重、日报全流程（订阅 → 聚合 → 阅读 → 日报），验证通过后把同一套流程推广到其他学科。不要把切口写成默认分类、默认订阅或默认示例；界面不设任何示例（2026-11-30 真机反馈轮已清空全部示例数据，出厂完全空白）。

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
│   ├── scheduler/             # Celery：日报 08:30 Asia/Shanghai、订阅轮询（只轮询用户订阅，无内置源）
│   ├── notifications/         # APNs（占位，未配置）
│   ├── seeds/                 # 演示导入 seed_demo.py（5 条公开源，默认 dry-run）
│   ├── tests/                 # pytest 106 个测试 + README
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
- Base URL 为空时工作在**本地 RSS 模式**（用户自行导入自己的 OPML 文件或添加订阅源）；填入后端地址后走 `/api/v1`。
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
./run_tests.sh   # 全量 133 passed（2026-11-30 D 组收尾重跑：Backend 106 + EmailWorker 27；必须从项目根跑）
python -m py_compile $(find Backend EmailWorker -name '*.py')  # 全过
```

### 演示种子（默认 dry-run，不写库）

```bash
cd Backend
python seeds/seed_demo.py
# 打印 5 条公开演示源（Nature、Science、arXiv cs.AI、bioRxiv、PubMed 示例检索）
```

加 `--write` 才写库（**需 Postgres 就绪后才跑，尚未执行过**）。出厂不预置任何订阅；演示源只是冒烟测试用的示例，用户应替换为自己的订阅。

## 关键规则

- 不爬 Google Scholar 网页；不绕付费墙；PDF 只存开放获取来源。
- 不编造论文、DOI、API Key；拿不到全文如实标注未核实。
- Crossref 每期最多 6–8 查询、间隔 2–3 秒，遇 429 指数退避；OpenAlex 不作主源。
- Scopus / WoS / CNKI 未验证；IEEE / ScienceDirect / Research Square / SSRN 均为 NEEDS_AUTH。
- 预印本与正式版关联、不合并、不删除。
