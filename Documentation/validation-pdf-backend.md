# ScholarFeed 验证报告：PDF 后端流程（2026-11-30）

> 范围：只做后端能做的部分——下载、磁盘缓存、PDF 有效性校验、元数据
> 提取（页数 / 大小 / 内嵌标题）、`PDFAsset` 入库。真机离线阅读留给用户
> 在 Mac / 真机上验证，不在本报告范围内。
>
> 只用开放获取的真实 PDF：样本来自 arXiv 公开 PDF，未绕任何付费墙，
> 未用任何付费 API、机构账号、学校邮箱。

验证日期：2026-11-30。实现：`Backend/ingestion/pdf_assets.py`；
回归测试：`Backend/tests/test_pdf_assets.py`（7 项，全部通过）。

## 1. 样本与验证结果

| 样本 | 来源 URL | 大小 | 页数 | 内嵌标题 | 校验 | 缓存复查 | PDFAsset |
|---|---|---|---|---|---|---|---|
| Attention Is All You Need（arXiv:1706.03762） | https://arxiv.org/pdf/1706.03762 | 2,215,244 字节 | 15 | 无（见 §2） | `%PDF-1.5` + `%%EOF`，有效 | 第二次下载命中缓存，未发网络请求 | 已写 1 行（source=arxiv） |
| Language Models are Few-Shot Learners（arXiv:2005.14165） | https://arxiv.org/pdf/2005.14165 | 6,768,044 字节 | 75 | 无（见 §2） | `%PDF-1.5` + `%%EOF`，有效 | 第二次下载命中缓存，未发网络请求 | 已写 1 行（source=arxiv） |

验证方式：临时脚本（未进仓库）调用 `download_pdf` / `extract_pdf_metadata` /
`record_pdf_asset`，下载到 `/tmp/scholarfeed_pdf_cache`，`PDFAsset` 写进
`/tmp/pdf_validation.db`（一次性 SQLite 库，验证用完即弃，不进仓库）。
两篇的大小与 `curl` 直接下载的字节数逐字节一致（2,215,244 / 6,768,044），
页数与文件内 `/Type /Page` 叶节点计数交叉核对一致（15 / 75）。

## 2. 如实记录的两个发现

1. **arXiv PDF 的内嵌 `/Title` 为空。** 两篇的 Info 字典里 `/Title ()`，
   提取结果为 `None`，这是如实返回，不是提取失败。标题应取发现来源
   （arXiv abs 页 / 论文元数据）的标题，模块不编造标题。
2. **页数不能取文件里第一个 `/Count`。** PDF 有嵌套页树，第一个
   `/Count` 是子树页数（本样本里是 6），不是全文页数。实现改为按
   `trailer → /Root → Catalog /Pages → /Count` 链路解析，叶节点计数作
   交叉核对，两篇两种方法一致（15 / 75）。

## 3. 模块行为（已实现并有回归测试覆盖）

- `download_pdf(url, dest_dir)`：缓存文件名为 URL 的 sha256，
  `<sha256>.pdf`；已缓存且校验有效时直接返回，不发网络请求；
  损坏的缓存条目删除后重下。50 MiB 上限（`Content-Length` 与流式
  读取双重检查），超限拒绝。非 PDF 响应（`Content-Type` 非 PDF 且
  体部无 `%PDF-` 魔数）拒绝，不落盘。
- `extract_pdf_metadata(data)`：纯标准库解析，无新增依赖；返回
  `size_bytes` / `page_count` / `title`（无标题时为 `None`）。
- `record_pdf_asset(session, paper_id, storage_key, source, size_bytes)`：
  写一行 `pdf_assets`（`source` 标明开放获取来源，如 `arxiv`）。
- 回归测试用测试内生成的最小合法 PDF（1–2 页、正确 xref、含
  `/Title`），覆盖缓存命中（mock 网络，只发 1 次请求）、非 PDF 拒绝、
  超限拒绝、元数据提取、空标题为 `None`、`PDFAsset` 入库；仓库里不
  放任何二进制 fixture，也不放下载的大文件。
- 环境适配（验证中真实踩到，已修）：本机沙箱的 `no_proxy` 含裸 IPv6
  条目（`::1`），httpx 0.29 默认 `trust_env=True` 会把它解析成 URL
  模式而直接抛 `InvalidURL`；模块改为显式取 `HTTPS_PROXY` 作代理、
  `trust_env=False`，并把 `SSL_CERT_FILE` 显式传给 `verify`（出口代理
  做 TLS 拦截时仍要校验其 CA，不断校验）。无代理、无 `SSL_CERT_FILE`
  的部署环境下行为就是直连 + 默认校验。

## 4. 未做、留待后续

- 未接任何路由或定时任务：PDF 下载目前是模块能力，未接入
  `/papers/{id}` 或日报生成；接线时调用方传开放获取 URL 即可。
- 未做真机离线阅读：iOS Reader 侧的下载、离线缓存与 PDF 渲染
  （`Features/Reader/ReaderView.swift` 现有远程下载逻辑）留给用户
  在 Mac / 真机上验证。
- 未碰付费墙：模块不解析 DOI 到非开放获取副本，不跟随需认证的链接。
