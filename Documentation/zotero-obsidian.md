# Zotero 双向同步与 Obsidian 导出（第二档，2026-11-30）

## Zotero 双向同步

- 入口：Library → “Zotero 同步”分区页（`iOS/Features/Library/ZoteroSyncView.swift`）。
- 后端路由（`Backend/api/routers/zotero_sync.py`，挂在 `/plugins` 与 `/api/v1/plugins` 下）：
  - `GET /plugins/zotero/status`：恒 200，返回 connected / has_key / user_id_configured / 中文原因。
  - `POST /plugins/zotero/pull`：`{collection?, since?, limit?, local_items?}`，拉回条目 `{title, authors, year, doi, url, key, updated_at, collection}`；供 `local_items` 时返回 `conflicts`。
  - `POST /plugins/zotero/push`：返回 `{pushed, failed, successful}`；论文含标题/作者/年份/DOI/URL/摘要，笔记可推成同批子 note。
- 适配器：走已有 `Backend/plugins/zotero.py`（新增 `fetch_items` / `normalise_item` / `push_items` / `detect_conflicts`），401/403/404 映射为中文 `PluginError`，30 秒超时。
- 冲突：按 DOI、否则归一化标题匹配，`updated_at` 最新者胜，平局归远端；无时间戳、时间戳相等、单边独有均不算冲突；只返回冲突列表、不静默覆盖。
- 未接 Key 或未填 user ID：pull/push 返回 502 + 中文原因（含“去设置 → 插件 → Zotero”指引）。Key 不经路由、不记录、不返回。
- iOS 拉回条目经 `Store.upsertPapers` + `AppState.toggleSaved` 写入 Library 收藏，`source` 标为 `"Zotero"`；最近同步时间存 UserDefaults。
- 局限：Zotero 只给 `date` 年份，`publishedAt` 留空、不虚构 1 月 1 日；`SourceType` 无 Zotero 成员，来源靠 `source == "Zotero"` 标明；本地论文没有编辑时间戳，冲突检测用的本地 `updated_at` 是 `publishedAt`，本地改过笔记/高亮不会刷新该戳，可能漏判本地新改动；推送时文章笔记默认不带（Reader 笔记的出口是 Obsidian 导出）。

## 笔记导出到 Obsidian

- 入口：Reader ••• 菜单 → “导出到 Obsidian”（`iOS/Features/Reader/ObsidianExportSheet.swift`）。
- 内容：Markdown 含标题、作者、年份、DOI/原文链接、摘要、高亮列表（含每条笔记）、文章笔记、AI 解读六字段（含 quotes 引用块）；缺失段落写“未提供”，不编。后端生成器 `Backend/plugins/obsidian.py` 的 `build_paper_markdown` 与 iOS 本地生成器同结构同文案。
- 文件名：默认“论文标题-年份.md”，`sanitize_filename` 去掉 `/ \ : * ? " < > |` 与控制字符、折叠空白、去尾部点/空格、空标题 fallback“未命名论文”、100 字符上限。
- 流程：导出前确认 vault（默认读插件页已存的 vault，可改写回）与文件名、内容预览；`canOpenURL` 校验后走 `obsidian://new` 打开；未装 Obsidian、未填 vault、生成链接失败均给明确中文原因；导出成功提示去 Obsidian 里查看。
- 导出内容里无任何 API Key（`build_paper_markdown` 不接受 Key 参数；测试用哨兵值断言）。
- 注意：无后端 Obsidian 导出路由（iOS 端 Markdown 是本地生成的）；如需服务端生成，可在 `plugins.py` 加一个薄路由调 `obsidian.export_paper_note`。
