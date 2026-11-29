# ScholarFeed — Mail-to-Feed Engine (EmailWorker)

把学术提醒邮件（Google Scholar Alert、PubMed、Scopus、WoS、CNKI、各出版商
TOC、IEEE）拆成一条条独立的 **PaperDraft**，供 Backend 入库、去重、展示。
一封含 10 篇论文的 Scholar Alert 邮件 → 10 条 PaperDraft，不是 1 条邮件记录。

> 样本说明：`samples/` 下所有邮件均为**示例数据，非实时检索结果**；
> 论文标题为虚构示例，DOI 字段为空或 `EXAMPLE-DOI-*` 占位符，不代表真实论文。

## 目录结构

```
EmailWorker/
├── worker.py            # 入口：handle_inbound_email(raw_bytes) -> 结构化任务 JSON
├── cloudflare_worker.js # 真正的 Cloudflare Email Worker 入口（JS，见下）
├── forwarder.py         # IMAP 拉取 + 各邮箱接入说明（Gmail/Outlook/QQ/163/学校邮箱）
├── mime.py              # MIME 解析：multipart、HTML 转文本、附件
├── router.py            # 来源识别：发件人域名 + 主题 + 正文特征 → 解析器
├── models.py            # PaperDraft 数据模型 + DOI 去重
├── corrections.py       # 人工纠正记录（JSONL，可审计、可回放）
├── manual_import.py     # 手动导入 CSV/JSON → PaperDraft（CNKI 首选路径）
├── parsers/             # 10 个解析适配器（各 1 个文件）
│   ├── base.py          # 共享工具（DOI/PMID/arXiv 提取、URL 解包）
│   ├── scholar.py  pubmed.py  scopus.py  wos.py  cnki.py
│   ├── springer_nature_toc.py  elsevier_toc.py  wiley_toc.py
│   ├── ieee_alert.py  generic.py
├── samples/             # 每解析器 1–2 个真实格式样本（.eml，示例数据）
├── tests/               # 每解析器 1 个测试文件 + router/mime/worker/导入测试
└── requirements.txt     # 标准库为主 + beautifulsoup4/lxml（可选，有兜底）
```

## Backend 调用接口（给 Backend 留的契约，本目录不改 Backend 代码）

### 输入：`worker.handle_inbound_email(raw: bytes) -> dict`

`raw` 为整封邮件的 RFC 822 原始字节（Cloudflare 侧 `message.raw` 或本地
`.eml` 文件内容）。也可先用 `mime.parse_email_bytes(raw)` 得到
`ParsedEmail` 再调 `worker.handle_parsed_email(email)`。

### 输出 JSON

```json
{
  "status": "ok | partial | error",
  "parser": "scholar",
  "drafts": [
    {
      "title": "示例研究：基于深度学习的 EEG 运动想象解码方法",
      "authors": "王示例, 李测试",
      "journal": "示例神经科学杂志",
      "published_date": "2026-11-20",
      "doi": "",
      "pmid": "",
      "arxiv_id": "",
      "abstract_snippet": "邮件里的摘要摘录……",
      "source_url": "https://scholar.google.com/scholar?...",
      "source_type": "scholar_alert",
      "raw_ref": "该条目在邮件中的原文片段（供人工核对）"
    }
  ],
  "errors": [],
  "message_id": "<...>",
  "from": "scholaralerts-noreply@google.com",
  "subject": "Scholar Alert - [ EEG decoding ]"
}
```

字段规则：

- `published_date` 为 ISO `YYYY-MM-DD`；邮件里没有可确认日期时留 `""`，**不猜日期**。
- `doi` / `pmid` / `arxiv_id` 未知时留 `""`，**不编造**；样本数据用 `EXAMPLE-DOI-*`。
- `source_type` 取值：`scholar_alert`、`pubmed_alert`、`scopus_alert`、
  `wos_alert`、`cnki_alert`、`springer_nature_toc`、`elsevier_toc`、
  `wiley_toc`、`ieee_alert`、`generic`、`manual_import`。
- 去重：以 DOI 为主（见 `monitor-plan.md`），无 DOI 时用
  `title + first author`；`models.dedupe_drafts()` 已实现。
- `status: "partial"` 表示某解析器抛错、已降级走 generic 兜底；
  `errors` 列出原因；无法识别的邮件永远保留原文（generic 解析器），不丢信。

### 手动导入（CNKI 等无邮件解析时）

```bash
python -m EmailWorker.manual_import papers.csv --source-type cnki_alert
python -m EmailWorker.manual_import papers.json --source-type cnki_alert --out drafts.json
```

CSV/JSON 列名即 PaperDraft 字段名；无 DOI 的行保持 `doi=""`。

### 人工纠正

```python
from EmailWorker.corrections import new_correction, append_correction
rec = new_correction(draft, {"title": "完整标题"}, corrected_by="pamuk",
                     reason="解析器截断了标题")
append_correction("corrections.jsonl", rec)   # JSONL，可审计、可回放
```

## 接入方式对照表

| 方式 | 适用 | 状态 | 说明 |
|---|---|---|---|
| **Cloudflare Email Workers**（推荐） | 长期自动接入 | 待部署，需用户提供域名/地址 | 见下节；JS 入口 `cloudflare_worker.js` 转发原始 MIME 给本 Python 服务解析 |
| **专属订阅邮箱 + IMAP 拉取** | 第一版 | 代码已就绪，未实测 | `forwarder.ImapFetcher`；各订阅都指向一个专用邮箱，只读该邮箱 |
| **邮件转发到专用邮箱** | 第一版 | 代码已就绪，未实测 | 各邮箱设转发规则 → 专用邮箱 → IMAP 拉取或 Cloudflare 收件 |
| **Gmail 整邮箱 OAuth 读取** | 不推荐做第一版 | 未做，需单独决策 | 完整读取涉及 Google OAuth 审核与“未验证应用”警告，且隐私暴露面大；见 `forwarder.py` 头部说明 |
| **本地 .eml 投递模拟** | 开发/测试 | 已验证 | `python -m EmailWorker.worker --eml samples/scholar_alert_10.eml` |

## 本地测试

```bash
cd ~/workspace/scholarfeed
python3 -m venv /tmp/sf-venv && /tmp/sf-venv/bin/pip install -r EmailWorker/requirements.txt
/tmp/sf-venv/bin/python -m pytest EmailWorker/tests/ -q
python3 -m py_compile EmailWorker/*.py EmailWorker/parsers/*.py EmailWorker/tests/*.py
# 单封邮件模拟投递：
/tmp/sf-venv/bin/python -m EmailWorker.worker --eml EmailWorker/samples/scholar_alert_10.eml
/tmp/sf-venv/bin/python -m EmailWorker.worker --local-dir EmailWorker/samples
```

实测结果（2026-11-30）：pytest **27 passed，0 failed**；
`py_compile` 全部文件通过。系统 Python 无 bs4/pytest 时引擎仍可用
stdlib 兜底跑通（Scholar 10 合 1 拆分已在纯 stdlib 下验证）。

## Cloudflare 部署步骤（需用户先提供以下东西）

**部署前提（未提供前无法部署，只能本地模拟）：**

1. 一个 Cloudflare 托管的域名（用于 Email Routing 收件，如 `mail.example.com`）
2. 专用订阅邮箱地址（如 `scholarfeed-alerts@example.com`），以及
   Cloudflare Email Routing 规则：发往该地址的邮件 → 本 Worker
3. 一个能跑 Python 3.10+ 的服务地址（VPS / Cloud Run / Fly.io 等），
   因为 **Cloudflare Email Workers 只能跑 JavaScript，不能直接跑 Python**；
   本目录的 `worker.py` 是解析核心，跑在该服务上
4. Backend 的邮件入库接口地址 + 共享密钥（`BACKEND_INGEST_URL`、`INGEST_TOKEN`）
5. 兜底收件地址（解析/入库失败时转发原始邮件人工处理，`FALLBACK_ADDRESS`）

**部署步骤：**

```bash
# 1. 部署 Python 解析服务（示例：任意主机）
pip install -r EmailWorker/requirements.txt
# 用你喜欢的方式暴露一个 POST /inbound 接口，收到 message/rfc822 后调
# worker.handle_inbound_email(raw) 并返回 JSON（见上节输出格式）

# 2. 配置 Cloudflare Worker secrets
npx wrangler secret put FEED_ENGINE_URL       # https://<你的服务>/inbound
npx wrangler secret put BACKEND_INGEST_URL    # https://<backend>/api/v1/ingest/email
npx wrangler secret put INGEST_TOKEN
npx wrangler secret put FALLBACK_ADDRESS

# 3. 部署 JS 入口并在 Cloudflare Dashboard 配 Email Routing 规则
npx wrangler deploy   # 入口见 cloudflare_worker.js
```

## 已知限制（诚实标注，不假装已验证）

- **CNKI**：无公开 API/RSS；订阅/提醒接口可用性**未验证**，需实测。
  v1 只做邮件解析（尽力而为）+ 手动导入（`manual_import.py`）。
  详见 `parsers/cnki.py` 文件头大写注释。
- **Scopus / WoS**：Alert 邮件可解析；API 需机构授权，**未验证**，
  本引擎不调 API、不假设能调通。
- **真实邮件格式**：解析器按公开的邮件格式写成，只在 `samples/` 的
  示例邮件上验证过；第一次收到真实邮件时，应先跑本地模拟核对，
  格式有出入时按 `corrections.py` 记录并修解析器。
- **附件 PDF**：目前只收集附件元数据，不解析 PDF 全文（后续步骤）。
- **Gmail 整邮箱读取**：v1 不做，见 `forwarder.py` 头部风险说明。
- 不爬 Google Scholar 网页，不绕付费墙，不编造论文/DOI/API Key。
