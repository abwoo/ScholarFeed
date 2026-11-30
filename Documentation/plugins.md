# 插件（Plugins）

设置里有一个「插件」入口（`iOS/Features/Settings/PluginListView.swift`），
管理三类适配器：搜索、正文抓取、笔记导出、保存引用。插件是清单里的
适配器，不是应用商店：不加载、不运行任意第三方代码，不执行用户粘贴的
任何代码。自定义插件只记录名字、类型与入口地址。

## 插件清单格式

清单是数据文件，不是代码硬编码。后端与 iOS 读同一字段名：

| 字段 | 含义 |
| --- | --- |
| `id` | 唯一标识，如 `exa` |
| `name` | 显示名，如 `Exa` |
| `description` | 能干什么，一句话 |
| `type` | `search`（搜索）/`notes`（笔记）/`reference`（引用）/`other` |
| `capabilities` | 能力列表，如 `["学术搜索", "抓取全文正文"]` |
| `auth` | `api_key` / `url_scheme` / `none` |
| `entry_url` | 入口地址，如 `https://api.exa.ai` |
| `requires_key` | 是否需要 Key |
| `key_env_var` | Key 对应的环境变量名，如 `EXA_API_KEY`，无 Key 的插件为 `null` |
| `config_keys` | 非敏感配置项，如 Obsidian 的 `["vault"]`、Zotero 的 `["user_id"]` |

- 后端：`Backend/plugins/registry.json`（`Backend/plugins/registry.py` 加载）
- iOS：`iOS/Core/Plugins.json`（`iOS/Core/PluginRegistry.swift` 加载）

加一个插件只需在两个 JSON 里加一条记录，字段名保持一致；
删一条记录即下架。用户安装的插件状态（开关、配置、自定义插件、
删掉的插件）存在本地：后端是 `plugin_records` 表（见下），iOS 是 UserDefaults。

## 增删开关

每张卡片显示名字、能干什么、接没接上、开还是关。

- **新增**：从插件清单选一个点「添加」，或填名字、类型、入口地址
  自定义加一个。重复名字加不上（后端报 409）。
- **删除**：卡片上的「删除」，确认后移除；已保存的 Key 一并清除。
  删掉的插件可以从清单里重新添加。
- **开启 / 关闭**：卡片上的开关。开启一个没接上的插件不会假装
  能用，卡片会显示未连接的原因（见下）。
- **断开**：清除已保存的 Key，插件留在列表里，状态变回未连接。
  部署者在环境变量里设的 Key 不受「断开」影响（那不是应用存的）。

后端接口（裸路由与 `/api/v1` 下各挂一份，与其它路由一致）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/plugins/` | 列表：每插件含 `enabled`、`connected`、`connection_status`、`status_reason`（中文原因）、`has_key`（只有布尔值，永不回显 Key） |
| GET | `/plugins/{id}` | 单个插件 |
| POST | `/plugins/` | 安装：`{"builtin_id": "exa"}` 装内置，或 `{"name", "type", "entry_url", ...}` 自定义；可选 `api_key` |
| DELETE | `/plugins/{id}` | 删除（404：未安装） |
| POST | `/plugins/{id}/enable` | 开启 |
| POST | `/plugins/{id}/disable` | 关闭 |
| POST | `/plugins/{id}/disconnect` | 清除已存 Key |
| POST | `/plugins/{id}/config` | 非敏感配置，如 `{"config": {"vault": "我的笔记库"}}`，只保留清单里 `config_keys` 声明的项 |

## Key 存在哪

- **iOS**：粘贴的 Key 只存钥匙串（Keychain），service 名是
  `scholarfeed-plugin-<id>-api-key`，不回显、不进 UserDefaults、不进代码。
  Obsidian vault 名、Zotero 用户 ID 不是秘密，存在 UserDefaults 的插件记录里。
- **后端**：正式用法是在部署环境里设环境变量（`EXA_API_KEY`、
  `ZOTERO_API_KEY`）。通过 `POST /plugins/` 粘贴的 Key 只存在后端
  进程内存里（`Backend/plugins/store.py` 的 `_KEY_STORE`，并同步到
  `os.environ` 供适配器读取），重启即丢，绝不写磁盘、绝不回显。
  `GET /plugins` 只返回 `has_key: true/false`。
- **代码与测试里没有任何真实 Key**：测试用的 `test-key-not-real-12345`
  是假值，只在测试进程内使用；grep 核查见本文件末尾。

## Exa：怎么接

1. 打开 https://dashboard.exa.ai/api-keys ，登录你的 Exa 账号。
2. 点创建 API Key，复制下来（页面只显示一次）。
3. 回到 ScholarFeed → 设置 → 插件 → Exa 卡片，粘贴到「粘贴 API Key」，
   点「保存 Key 到钥匙串」（iOS）；或通过 `POST /plugins/` 传 `api_key`
   交给后端（只存进程内存，重启需重贴；正式部署请设 `EXA_API_KEY`
   环境变量）。
4. 卡片变「已连接」后可用。搜索走 `POST https://api.exa.ai/search`，
   抓正文走 `POST https://api.exa.ai/contents`，请求头 `x-api-key`。
   Exa 每月有免费额度，额度用完会报 429，卡片与接口都会明说
   「免费额度已用完或请求过于频繁」，不会假装搜到了。
   ScholarFeed 内调用 Exa 有两条真实路径（2026-11-30 第一档能力轮）：
   全文管线在 (a)–(d) 来源全部失败时调 `get_contents` 兜底（见
   `Documentation/fulltext.md`），以及 `POST /plugins/exa/search`
  （与 `/api/v1/plugins/exa/search` 双挂）供 Reader“用 Exa 找相关全文”
   调用；未接 Key 时返回 502 + 中文原因，不再报 404。
5. 无 Key 时：所有调用直接报「未连接：未配置 Exa API Key。请先到
   dashboard.exa.ai/api-keys 登录并创建一个 Key……」，不返回假结果。

## Obsidian：怎么配

1. 在 Obsidian 里确认你的 vault 名称（左下角显示的那个）。
2. ScholarFeed → 设置 → 插件 → Obsidian 卡片，填 vault 名称并保存。
3. 卡片变「已连接」后，「在 Obsidian 中新建测试笔记」会用
   `obsidian://new?vault=…&file=ScholarFeed/….md&content=…` 打开
   Obsidian 建笔记；打开已有笔记用 `obsidian://open?vault=…&file=…`。
4. 无 vault 配置时：导出拒绝并报「未连接：未配置 Obsidian vault，
   请在插件设置里填写 vault 名称」，不会建到错误的 vault 里。
5. Obsidian 不需要 Key、不走网络：后端不写你的 vault，只拼 URL，
   由 iOS 端打开。

## Zotero：怎么配

1. 打开 https://www.zotero.org/settings/keys ，登录后创建一个 API Key，
   记下你的用户 ID（同一页面可见）。
2. ScholarFeed → 设置 → 插件 → Zotero 卡片，粘贴 Key 保存到钥匙串，
   再填用户 ID 并保存。
3. 卡片变「已连接」后可用。保存走
   `POST https://api.zotero.org/users/{user_id}/items`，请求头
   `Zotero-API-Key`。Key 建议只给写入自己文库所需的权限。
4. 无 Key 时报「未连接：未配置 Zotero API Key……」；有 Key 没填用户 ID
   时报「未配置 Zotero 用户 ID」；Key 无效报 401、权限不足报 403，
   原因都用中文明说。

## 失败时说什么

| 情况 | 提示 |
| --- | --- |
| Exa / Zotero 没 Key | 未连接：未配置 API Key，请到对应官网创建后粘贴 |
| Exa 额度用完 | 免费额度已用完或请求过于频繁（429），请稍后再试 |
| Key 无效 | API Key 无效（401），请检查后重新粘贴 |
| Zotero 没用户 ID | 未配置 Zotero 用户 ID |
| Zotero 没写权限 | 该 Key 没有写入此文库的权限（403） |
| Obsidian 没 vault | 未连接：未配置 Obsidian vault |

## 没做的事

- 插件状态持久化已做（2026-11-30 插件找不到修复轮）：后端写
  `plugin_records` 表（`Backend/models.py` 的 `PluginRecord`），安装 /
  开关 / 删除 / 自定义插件 / 非敏感配置全部写表，重启后端后从表里
  恢复；表里没有 Key 列，粘贴的 Key 仍只存进程内存或环境变量。
  iOS 端删除 / 开关 / 配置走 UserDefaults overrides，重启后还在；
  清单加载失败时用代码里的三条记录兜底，列表永不为空；后端列表
  合并是非破坏性的——只合 enabled / connected 状态，永不删本地
  插件、永不把本地列表替换成空、永不复活用户已删的插件。
- 没有插件市场、没有远程加载代码：自定义插件只是记录，不会执行。
- iOS 端没有编译验证：本机无 Xcode/Swift 工具链，`PluginRegistry.swift`
  与 `PluginListView.swift` 按仓库既有模式（AppState 的 `@Observable`
  写法、KeychainHelper、@AppStorage）手写并逐行自查，需在 Mac 上
  Xcode 编译通过后再合入；另需确认 `iOS/Core/Plugins.json` 已进
  Copy Bundle Resources。
- 入口：Today 工具栏齿轮 → 设置 → 顶部「插件」行（带数量，如“3 个插件”）
  → 插件列表。设置页标题是中文「设置」。

## 无真实 Key 核查

```bash
cd ~/workspace/scholarfeed
grep -rn "EXA_API_KEY\s*=\s*['\"][^'\"]" Backend/plugins/ iOS/ --include="*.py" --include="*.swift" --include="*.json"
grep -rniE "sk-[A-Za-z0-9]{10,}|exa_[A-Za-z0-9]{10,}" Backend/plugins/ iOS/Core/PluginRegistry.swift iOS/Features/Settings/PluginListView.swift Documentation/plugins.md
# 两条都应无输出（只有环境变量名与 "test-key-not-real-12345" 假值）
```
