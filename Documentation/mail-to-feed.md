# Mail-to-Feed：邮件提醒 → 论文

> 实现位置：`EmailWorker/`（Python）。状态：解析器与路由已在自造样本上通过测试；**未用真实邮件验证、未部署、IMAP 未实测**。本文只写已实现的部分，未验证的明确标出。

## 1. 部署形态（先读懂，再动手）

Cloudflare Email Workers 运行 JavaScript/TypeScript，**不能直接跑 Python**。因此部署需要两块拼在一起：

1. `EmailWorker/cloudflare_worker.js` —— 真正的 Cloudflare 入口：收到入站邮件后，把原始 MIME POST 给 Python 服务。
2. 本目录的 Python 代码（`worker.py` 等）——跑在**别处**：一台小 VPS、Cloud Run、Fly.io 容器，或任何能跑 Python 3.10+ 且能从公网访问的主机。

**部署当前被阻塞**，缺用户提供的两样东西：一个 Cloudflare 托管的域名、一个转发/目标地址（见 `EmailWorker/README.md`）。在拿到之前，只能用**本地模拟**：

```bash
cd ~/workspace/scholarfeed
/tmp/sf-venv/bin/python -m pytest EmailWorker/tests/ -q   # 从项目根跑，见 §5
python -m EmailWorker.worker --local-dir EmailWorker/samples/
```

公开接口（供 Backend 调用，见 `EmailWorker/README.md`「Backend 调用接口」）：

```python
handle_inbound_email(raw: bytes) -> dict
# {"status": "ok"|"error", "parser": str, "drafts": [PaperDraft], "errors": [str], "message_id": str}
handle_parsed_email(parsed: ParsedEmail) -> dict   # 同上，入参为已解析邮件
```

Backend 侧只有薄接口占位（`Backend/adapters/email/`），邮件解析结果进库的接线尚未做。

## 2. 处理流水线

```
.eml / 入站 MIME
  → mime.py：解析 RFC 822（发件人、主题、text/html 正文、附件清单）
  → router.py：route() 按优先级判定解析器（发件域 → 主题关键词 → 正文标记）
  → parsers/<来源>.py：抽出每篇论文的标题 / 作者 / 期刊 / DOI / 链接
  → models.py：dedupe_drafts() 跨解析器去重
  → 返回 {parser, drafts, errors, message_id}
```

**永不静默丢失**：解析器抛异常只记进 `errors`，不拖垮 worker；什么都没解析出来时，整封邮件保留为一条 generic draft，留待人工纠正（`corrections.py`）。

## 3. 路由规则（router.py）

按优先级：发件域、主题关键词、正文标记。两个容易误判的点已在代码里处理：

- `elsevier.com` 同时服务 **Scopus 提醒**与 **Elsevier / ScienceDirect TOC 邮件**：只凭域名不够，需主题/正文里有 `scopus` 佐证才判 Scopus。
- `Table of Contents` 是 Springer、Elsevier、Wiley 共用的主题：单凭主题不路由，必须有发件域或正文链接里的出版商信号。

## 4. 解析器清单（10 个，全部只在自造样本上验证）

| 解析器 | 来源 | 样本 | 说明 |
|---|---|---|---|
| `scholar` | Google Scholar Alert | `scholar_alert_10.eml` | **10 合 1 拆分**：一封提醒含 10 篇论文，逐条拆开 |
| `pubmed` | PubMed / NCBI 提醒 | `pubmed_alert_2.eml` | 发件域 `ncbi.nlm.nih.gov` / `nlm.nih.gov` |
| `scopus` | Scopus Alert | `scopus_alert_2.eml` | 需 `scopus` 佐证（见 §3） |
| `wos` | Web of Science / Clarivate | `wos_alert_2.eml` | 发件域 `clarivate.com` / `webofscience.com` |
| `ieee_alert` | IEEE 提醒 | `ieee_alert_2.eml` | 发件域 `ieee.org` 或正文含 `ieeexplore.ieee.org` |
| `springer_nature_toc` | Springer / Nature TOC 邮件 | `springer_nature_toc_2.eml` | 期刊官网目录邮件 |
| `elsevier_toc` | Elsevier / ScienceDirect TOC | `elsevier_toc_2.eml` | 与 Scopus 同域，靠路由规则区分 |
| `wiley_toc` | Wiley TOC 邮件 | `wiley_toc_2.eml` | 期刊官网目录邮件 |
| `cnki` | CNKI（知网）提醒 | `cnki_alert_2.eml` | **样本为自造格式**；CNKI 无公开 API/RSS，真实邮件格式未验证 |
| `generic` | 未识别 | `generic_unknown_1.eml`、`generic_with_dois.eml` | 兜底：保留原文、抽 DOI，不丢邮件 |

依赖：标准库覆盖邮件解析、IMAP、HTTP；只有 HTML 解析建议装 `beautifulsoup4` / `lxml`，缺失时退化为标准库 `html.parser`（非致命）。见 `EmailWorker/requirements.txt`。

## 5. 测试（2026-11-30 联调重跑结果）

```bash
cd ~/workspace/scholarfeed
python -m pytest EmailWorker/tests/ -q
# 27 passed（14 个测试文件，27 个测试函数）
```

**必须从项目根目录跑**：`tests/conftest.py` 导入 `EmailWorker.mime`（包名导入）。在 `EmailWorker/` 目录内直接跑会报 `ModuleNotFoundError: No module named 'EmailWorker'`——这是已知的调用方式问题，不是代码 bug（联调 D 已验证两种跑法）。

样本说明：`samples/` 下 11 封 `.eml` 全部为**自造样本**（按各来源的公开格式手工构造），不是用户真实邮箱里的邮件。测试通过只证明“解析器按预期处理了这些样本”，不证明能处理真实邮件。

## 6. 未验证清单（上线前必须逐项闭合）

1. **真实邮件**：没有一封真实提醒邮件跑通过；真实邮件的格式漂移（尤其是 CNKI、Scopus、WoS 的 HTML 结构）是最大风险。
2. **Cloudflare 部署**：`cloudflare_worker.js` 未部署；缺 Cloudflare 托管域名 + 转发/目标地址。
3. **IMAP 未实测**：`forwarder.py` / `manual_import.py` 的收件路径没有连过真实邮箱。
4. **CNKI**：无公开 API/RSS，解析器基于假设格式写成；需用户发一封真实 CNKI 提醒邮件才能验证与修正。
5. **Scopus / WoS API**：未验证（与 Backend 的 NEEDS_AUTH 状态一致）。
6. **进库接线**：解析出的 drafts 尚未接入 Backend（`adapters/email/` 为占位）。
