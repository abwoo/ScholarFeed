# AI 解读：通用 AI 接口（A 组，2026-11-30）

ScholarFeed 的 AI 解读是一个**通用接口**：不写死任何一家模型、不依赖
任何一家厂商。后端与 iOS 共用同一组配置名（`baseURL` / `apiKey` /
`model`），任意 OpenAI 兼容端点都能接。

默认只用免费公开源；AI 解读是可选增强，不是前置条件。不配 Key 时
核心功能（Today / Feeds / Search / Library / Reader、抽取式摘要）
全部正常，只是不提供 AI 深讲。

## 配置三项

| 项 | 后端（环境变量） | iOS（设置 → AI 解读） | 默认值 |
|---|---|---|---|
| Base URL | `SCHOLARFEED_AI_BASE_URL` | Base URL 输入框 | `https://api.openai.com/v1`（仅示例地址） |
| API Key | `SCHOLARFEED_AI_API_KEY` | Key 输入框 → 存钥匙串 | 空（空 = 未配置，不编默认值） |
| 模型名 | `SCHOLARFEED_AI_MODEL` | 模型名输入框 | 空（空 = 未配置，不编默认值） |
| 温度 / 最大 token | `SCHOLARFEED_AI_TEMPERATURE` / `SCHOLARFEED_AI_MAX_TOKENS` | 固定 0.2 / 2000（iOS 直连时） | 0.2 / 2000 |

后端配置见 `Backend/api/config.py` 的 `AIConfig`（`SCHOLARFEED_AI_`
前缀，一次读环境变量）；iOS 配置见 `iOS/Core/AIConfig.swift`
（`AIConfig` / `AIConfigStore`）。

## Key 存在哪

- **后端**：只从环境变量读（`SCHOLARFEED_AI_API_KEY`），不写进代码、
  不进聊天、不进仓库。`Infrastructure/.env.example` 里只有空占位。
- **iOS**：只存 Keychain（service `scholarfeed-ai-api-key`），绝不存
  UserDefaults / SwiftData / 代码。设置页只显示“已配 / 未配”，
  从不回显 Key 本身；清除按钮可随时删掉。
- **接口**：`GET /ai/config` 只返回四个布尔值（是否配齐、base_url
  是否已配、model 是否已配、有无 Key），绝不返回 Key 本身、也不返回
  base_url 与模型名。`GET /ai/config` 返回示例：
  `{"configured": false, "base_url_configured": true, "model_configured": false, "api_key_configured": false}`。

## 双轨分工

| 引擎 | 在哪跑 | 能力 | 要 Key 吗 |
|---|---|---|---|
| 设备端 Apple Intelligence | iOS 本机（Foundation Models，iOS 26 + 系统模型可用） | 只做**短摘要与关键点**，不做深讲 | 不需要 |
| 通用 API 模型 | OpenAI 兼容端点 | 结构化深讲（见下） | 需要（设备 Key 或后端 Key） |

- 设备端不可用时（模型未下载、设备不支持）明确提示，不静默降级、
  不悄悄改走另一条。
- 通用 API 模型优先用设备钥匙串里的 Key 直连用户自己的端点；
  设备未配 Key 但配了后端地址时，走后端 `POST /ai/interpret`
  （后端用自己的环境变量 Key）；两边都没配时明确报未配置。

## 手动触发

- 解读**只在 Reader 里点“AI 解读”时跑**：没点不跑、不自动、不后台跑。
  打开 Reader 只读缓存，不发任何请求。
- 点后可选引擎：设置里两条引擎都能选、都能关，默认引擎在设置里选其一；
  点“AI 解读”时可临时换引擎；只有一条启用时直接跑，不再多问一次。
- 两条路都没有（都关了、或都没配）时，退回已有的抽取式摘要，
  不编内容、不显示假的解读。

## 解读结果与诚实规则

`POST /ai/interpret`（后端；iOS 直连时同样结构）入参二选一：

- `paper_id`（DOI 或数据库 id，后端从库里取标题与摘要），或
- `title` + `abstract`（+ 可选 `full_text`，只接受开放获取全文）。

返回六个字段，每条都是 `{"text": "...", "quotes": ["..."]}`：

1. 研究问题（research_question）
2. 逻辑链（logic_chain）
3. 方法深讲（method_deep_dive）
4. 验证方法（validation_methods）
5. 局限（limitations）
6. 可借鉴点（reusable_points）

另带 `basis`（`abstract` | `full_text`）与 `model`。

- 每个 `quotes` 必须是原文中逐字出现的句子：后端与 iOS 都会逐字核验，
  编造的引用直接丢掉，不替换、不保留。
- **没拿到全文时，方法深讲与验证方法写“未核实”，不编内容**；
  全文细节无法确认时同样写“未核实”，不要猜测。空字段也写“未核实”。
- 模型返回非法 JSON 时直接丢弃，报“未编造解读”，不拼凑结果。

## 缓存规则

- 结果按**论文 id + 引擎**缓存（iOS：UserDefaults，JSON 编码；
  缓存里只有解读文本，不含任何 Key）。
- 重复点开同一篇直接读缓存，**不重复调用、不重复花钱**；换引擎
  会重新解读（不同引擎的结果分开缓存）。
- 点“重新解读”会清掉该引擎的缓存再跑一次（仍是手动触发）。

## 错误（中文原因，不泄露 Key）

| 情况 | 后端状态码 | 提示 |
|---|---|---|
| 未配置 Key / 模型 | 503 | AI 未配置：缺少 api_key / model…… |
| Key 无效或过期 | 502（上游 401） | AI Key 无效或已过期（401）…… |
| 触发限流 | 429 | AI 请求过于频繁（429）……稍等片刻再试 |
| 请求超时 | 504 | AI 请求超时…… |
| 服务端 / 网络失败 | 502 | AI 服务端出错 / 网络失败…… |
| 模型返回无法解析 | 502 | 返回了无法解析的内容，已丢弃，未编造解读 |

后端最多重试 2 次，只针对 429 / 5xx；iOS 不自动重试，失败就显示
中文原因，可点“重试”手动再跑。

## 接口一览

- `GET /ai/config` 与 `GET /api/v1/ai/config`：配置状态（四个布尔值）。
- `POST /ai/interpret` 与 `POST /api/v1/ai/interpret`：结构化解读。传 `paper_id` 时自动读 `FullTextCache` 里的全文（有全文 basis=full_text，无全文方法/验证字段强制“未核实”）。
- `POST /ai/ask` 与 `POST /api/v1/ai/ask`：就这篇问答。只根据本篇全文/摘要回答，答不出返回“这篇论文里没提到”，不串到别的论文；响应含 answer、quotes、basis、model。
- iOS 代码：`iOS/Core/AIConfig.swift`（配置模型 + Keychain）、
  `iOS/Core/AIClient.swift`（双轨调用 + 缓存）、
  `iOS/Features/Reader/ReaderView.swift`（“AI 解读”按钮与结果区）、
  `iOS/Features/Settings/AISettingsView.swift`（设置页）。
- 后端代码：`Backend/api/config.py`（`AIConfig`）、
  `Backend/intelligence/ai_client.py`（OpenAI 兼容调用 + 结构化解析）、
  `Backend/api/routers/ai.py`（两个端点）。
- 测试：`Backend/tests/test_ai_config.py`（全部用 fake transport，
  无真实网络调用；见下）。

## 测试

```bash
./run_tests.sh Backend/tests/test_ai_config.py
```

19 个测试，覆盖：三项可配（环境变量读入）、缺 Key 明确报错、
OpenAI 兼容请求体（URL / Authorization / model）、401 / 429（含重试
次数）/ 超时的中文错误、六字段齐全、编造引用被丢弃、无全文时
方法与验证字段强制“未核实”、有全文时保留、非法 JSON 被丢弃、
`/ai/config` 只返回布尔值且不含 Key、未配 Key 时 `/ai/interpret`
返回 503、`paper_id` 解析与 404 / 400。

## 协调人合并：SettingsView 插入代码

`AISettingsView` 已单独建好，**不要**直接改 `SettingsView.swift`
（别的组也在动）。请协调人在 `SettingsView.swift` 的 `Form` 里
找一个合适的位置（建议放在“AI 筛选”Section 之后），插入以下
3 行：

```swift
Section("AI 解读") {
    NavigationLink("AI 解读设置", destination: AISettingsView())
}
```

插入后设置页出现“AI 解读设置”入口，点进 `AISettingsView` 可配
Base URL / Key / 模型名、开关两条引擎、选默认引擎、清除 Key。

## 没做的事

- 未做真实网络调用测试（全部 fake transport / 依赖注入的 fake client）。
- 未在 Xcode 编译 iOS 代码（本机无 Xcode / Swift 工具链）：`AIConfig.swift`、
  `AIClient.swift`、`AISettingsView.swift` 与 `ReaderView` 的改动需在 Mac
  上编译验证，重点是 Foundation Models（`SystemLanguageModel` /
  `LanguageModelSession`）在 Xcode 26 下的 API 是否与所写一致。
- 未改 `SettingsView.swift`、`AppState.swift`、`Store.swift`（按任务要求，
  只给了上面 3 行插入代码，由协调人统一合并）。
- 未接语义搜索 / embedding、未做后台自动解读、未做跨设备同步——
  都不在本次任务内；解读只手动触发、只按论文缓存。
