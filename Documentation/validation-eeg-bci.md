# ScholarFeed 验证报告：EEG / BCI 切口（2026-11-30）

> 定位说明：这是通用产品的**首个验证切口**，不是产品默认值。
> 架构保持通用、出厂保持空状态；EEG / BCI 仅作为第一个跑通订阅—聚合—去重—日报
> 全流程的测试方向，验证通过后再扩到其他学科。本报告只写方法、数量、成功率，
> 不含任何个人订阅清单。

验证日期：2026-11-30。窗口：以当日为基准，优先取最近 7–14 天的最新论文；
PubMed / Europe PMC 检索本身按相关性返回，不限定发表日期，个别条目较旧，
已在日报中按日期排序并标注。

只用免费公开源：PubMed E-utilities、arXiv API / RSS、bioRxiv API、
Europe PMC REST API、期刊公开 RSS、Crossref / OpenAlex / Semantic Scholar
（本次未实际调用，仅作元数据补全候选）。未用任何付费 API、机构账号、
学校邮箱、CNKI、Cloudflare 域名、Apple 开发者账号。

## 1. 真实拉取结果

| 来源 | 调用方式 | 返回篇数 | 状态 |
|---|---|---|---|
| PubMed：EEG brain-computer interface | E-utilities esearch + efetch | 20 | ok |
| PubMed：EEG decoding | E-utilities esearch + efetch | 15 | ok |
| arXiv：`all:"EEG" OR all:"brain-computer interface"` | arXiv API（Atom） | 10（重试后） | 不稳定，见下 |
| arXiv：`cat:q-bio.NC` | arXiv API（Atom） | 10 | ok |
| arXiv RSS：q-bio.NC | rss.arxiv.org/rss/q-bio.NC | 0 | HTTP 200 但 0 项（空） |
| arXiv RSS：cs.AI | rss.arxiv.org/rss/cs.AI | 0 | HTTP 200 但 0 项（空） |
| bioRxiv：最近 7 天全量 | api.biorxiv.org details | 30 | ok（未按主题过滤，见 §4） |
| Europe PMC：EEG brain-computer interface | REST search，resultType=core | 25 | ok |
| Journal of Neural Engineering RSS | iopscience.iop.org/journal/rss/1741-2552 | 10 | ok，最新 2026-11-27 |
| Nature 主刊 RSS | nature.com/nature.rss | 20（取前 20，源共 75 项） | ok，最新 2026-11-27 |
| Nature Neuroscience RSS | nature.com/nneuro.rss | 0 | **已失效，见下（2026-11-30 复测：303 跳转到登录页，最终 404）** |
| Nature Neuroscience 替代地址 1 | nature.com/subjects/neuroscience.rss | 30 | ok（同主题的可用替代源） |
| Nature Neuroscience 替代地址 2 | nature.com/neuro.rss | 8 | ok（2026-11-30 复测，`check_feed` 判 ok；iOS 测试用的就是这个地址） |

合计原始池：170 条（含重试补拉的 arXiv 与 Nature 主题 RSS）。

**arXiv API 不稳定（实测记录）：** 同一条 OR 检索在约 1 小时内先连续 3 次
`RemoteDisconnected`（服务端无响应关闭连接），约 30 分钟后重试成功；
单条件检索 `all:EEG` 在另一轮又出现 1 次同类断连、重试 3 次后成功。
而 arXiv 的 `health_check`（小查询 `all:electron`，max_results=1）每次都
返回 200 ok。结论：arXiv export API 在本机网络下间歇性断连，不是确定性
失效；生产调度应加重试 + 退避，不应把一次失败判为源失效。
直接用 `https://export.arxiv.org/api/query` 小查询验证过，可通。

**arXiv RSS 空：** q-bio.NC 与 cs.AI 两个 RSS 在 2026-11-29 的抽测中也是
HTTP 200、0 项，本次复现。不是网络问题，是该 RSS 端点当前不返回条目；
arXiv 方向应走 API，不走 RSS。

## 2. 全流程：去重—分类—日报

- **去重：** 170 条原始 → 162 条唯一，去除 8 条重复。其中 6 条是
  Europe PMC 与 PubMed 的同一篇论文（DOI 精确匹配），2 条是 arXiv
  `cat:q-bio.NC` 与 `all:EEG` 检索的同一篇预印本（arXiv ID 精确匹配）。
  其余按标题相似度（阈值 85）+ 年份/作者比对，未发现标题近似重复。
  预印本与正式发表版按 `PaperVersion` 关联、不合并删除（本次池中未出现
  同题预印本—正式版配对，故无关联实例）。
- **分类：** 用清理后的 5 个通用簇（neuroscience、artificial_intelligence、
  signal_methods、clinical、hardware）对 78 条 EEG/BCI 相关条目分类。
  注意：本次相关性筛选本身用了 EEG 关键词，与 neuroscience 簇关键词
  重叠，所以 neuroscience 命中 78/78 不是独立信号；其余簇命中：
  clinical 15、artificial_intelligence 13、signal_methods 8、hardware 7。
  分类器可用，但簇分布不能当作独立的主题分布证据。
- **相关性筛选的误报：** 关键词筛选（EEG / BCI / neural 等）把 2 条明显
  非 EEG/BCI 的 bioRxiv 全量条目也筛了进来（多组学生存预测、肿瘤迁移），
  原因是 bioRxiv 接口返回的是最近 7 天全量、未按主题过滤，而 "neural"
  一词命中了摘要。日报正文已人工剔除这两条；结论：bioRxiv 方向需要
  服务端先按主题检索再入库，不能只靠关键词过滤。

### 验证日报（12 篇，2026-11-30）

前 3 篇标 ★ 值得精读并做深讲（见 §3）；其余为精简版。
摘要均来自各源 API / RSS 返回的摘要原文，本次拉取时摘要截断于 1500 字符，
深讲中凡摘要未给出的细节一律写“未核实”，不补编。

| # | 论文 | 来源 / 日期 | DOI / ID |
|---|---|---|---|
| ★1 | Long-term stability of cellular-resolution brain-computer interface recordings after stroke | J. Neural Eng. / 2026-11-27 | 10.1088/1741-2552/aec32c |
| ★2 | HSTTA: Hierarchical Selective Test-Time Adaptation for Label-Free Cross-Subject EEG-to-Image Retrieval | arXiv / 2026-11-25 | arXiv:2611.34153 |
| ★3 | EEG-World: Context-Conditioned Dynamics of the Watching Brain | arXiv / 2026-11-25 | arXiv:2611.32825 |
| 4 | Comprehensive benchmarking of EEG biomarkers for Parkinson's disease | J. Neural Eng. / 2026-11-26 | 10.1088/1741-2552/aebe69 |
| 5 | A translational platform for brain-computer interfaces and adaptive neuromodulation（CorTec Brain Interchange–BCI2000） | J. Neural Eng. / 2026-11-26 | 10.1088/1741-2552/aec198 |
| 6 | Decision-Aligned Value Learning for Selective Adoption of EEG Fusion in Human-Robot Collaboration | arXiv / 2026-11-25 | arXiv:2611.34451 |
| 7 | Recovering resting-state EEG during AM-tACS using dynamic adaptive stimulation artifact source separation（DASASS） | J. Neural Eng. / 2026-11-24 | 10.1088/1741-2552/aec0d1 |
| 8 | Overcoming subject variability in P300 decoding based on quantification by deep learning（SQ_EMoE） | Front. Neurosci. / 2026 | PMID 42991778，DOI 10.3389/fnins.2026.1940267 |
| 9 | Space-by-time semi-NMF: a decomposition approach for single-trial neural decoding | J. Neural Eng. / 2026-11-26 | 10.1088/1741-2552/aec2a9 |
| 10 | Comparison and extension of the Riemannian Procrustes analysis and tangent space alignment transfer learning for EEG | J. Neural Eng. / 2026 | PMID 43038655，DOI 10.1088/1741-2552/aec2aa |
| 11 | PFedHASNet: A Personalized Federated Hybrid Analog-Spike Network for Multi-Subject Motor Imagery EEG Decoding | arXiv / 2026-11-24 | arXiv:2611.32019 |
| 12 | EEGJev: A System One Decision Model and Benchmark for Multi-Task EEG Question Answering | arXiv / 2026-11-24 | arXiv:2611.32100 |

## 3. 前 3 篇深讲（基于摘要，未核实全文）

> 通则：以下深讲只依据各源返回的摘要原文；凡摘要没写的方法细节、
> 数据规模、代码/数据链接，均写“未核实/未提供”，不编链接、不推测数字。

### ★1 Long-term stability of cellular-resolution BCI recordings after stroke

- **研究问题与逻辑链：** 植入式 BCI 在脊髓损伤/运动神经元病上已显示出
  恢复行动与交流的潜力，但中风是获得性脑损伤最常见的原因；结构受损的
  人脑里能否长期获得稳定的皮层内单神经元记录，此前未知。逻辑链是：
  慢性中风 → 皮层大面积损伤 → 单神经元记录是否还稳定 → 若稳定，则
  慢性中风可作为 iBCI 的适应症。
- **方法（摘要所述）：** 1 名慢性失语中风受试者，右侧半球额顶区植入
  4 个 64 通道微电极阵列（与受损左侧语言网络同源对侧区）；跨 111 个
  session、1240 天追踪单位产量与信号质量，用波形追踪跨 session 识别
  同一神经元，包括跨长时间记录间隙的追踪。
- **结果（摘要所述）：** 单位产量与信号质量在 1240 天内保持稳定；
  短期与长期单位稳定性与既往无结构性脑损伤的 iBCI 受试者相当；
  被追踪单位的放电特性跨 session 一致。结论是首次证明大面积半球
  中风后仍可长期稳定记录单神经元。
- **可借鉴点：** 跨 session 波形追踪可作为长期 BCI 稳定性评估的
  方法模板；“同源对侧区植入”是对侧代偿思路的实例。
- **局限：** 单受试者（n=1），摘要未给出单位数量、解码性能、临床
  功能结局；中风类型/损伤范围单一，推广性未核实。
- **开源资源：** 未提供（摘要中未提及数据集、代码、预注册链接，
  需查全文核实）。

### ★2 HSTTA: Hierarchical Selective Test-Time Adaptation for Label-Free Cross-Subject EEG-to-Image Retrieval

- **研究问题与逻辑链：** 跨被试 EEG 到图像检索在新被试上性能大降，
  原因是被试间漂移；测试时自适应（TTA）可用无标签目标被试数据缓解，
  但现有方法难以按每条查询的预测置信度匹配监督粒度，导致很多查询
  得不到可靠伪标签。逻辑链是：置信度分层 → 按层给监督 → 伪标签
  质量提高 → 跨被试检索回升。
- **方法（摘要所述）：** HSTTA 框架：对图库图像嵌入建层次结构，用
  分层选择性预测按查询当前置信度分配监督粒度并据此构造自适应目标；
  Cross-Session Consistency Calibration（CSCC）无监督校准全局置信度
  阈值；Reciprocal Hierarchical Backoff（RHB）把缺乏反向匹配支持的
  查询移到更粗节点以防误差强化。
- **结果（摘要所述）：** 在两个公开 benchmark 上验证；在 THINGS-EEG2
  上比最强的 EEG 专用 TTA 基线 Top-1/Top-5 准确率提高 17.9（13.4）与
  8.9（3.7）个百分点（余弦/CSLS 排序下）；消融验证了各组件作用。
- **可借鉴点：** “按置信度分层给监督粒度”可迁移到其他跨被试 EEG
  任务；CSCC 的无监督阈值校准思路可用于无标签目标域的部署。
- **局限：** 摘要未给出第二 benchmark 的具体数字、基线名、计算开销；
  检索任务的结果不等于解码/分类任务的结果；方法细节（层次构建、
  阈值、训练配置）未核实。
- **开源资源：** 数据为公开 benchmark（THINGS-EEG2，摘要提及）；
  代码未提供（摘要中未提及代码链接，需查全文核实）。

### ★3 EEG-World: Context-Conditioned Dynamics of the Watching Brain

- **研究问题与逻辑链：** 脑编码模型通常只从视听输入预测神经响应，
  忽略了 ongoing 脑活动本身如何塑造个体响应。逻辑链是：用前 6 秒 EEG
  + 后续视听刺激预测未来 10 秒 EEG 频带功率动态 → 若可迁移的神经
  动态存在，则模型应在未见个体上也成立 → 从而区分“状态驱动”与
  “刺激驱动”的可预测性。
- **方法（摘要所述）：** EEG-World 递归世界模型；用 2584 小时、78 名
  受试者的连续 EEG 预训练，通过轻量被试特异 readout 适配未见个体；
  对照为历史感知的线性基线。
- **结果（摘要所述）：** 非线性递归预测优于线性基线，预测相关
  0.261 vs 0.233，预测时域优势 3.3 秒；校准后在 24 名未见个体中的
  23 名上优于线性基线；ongoing EEG 历史解释了大部分预测性能，
  但视频相关成分仍有额外贡献；V-JEPA 2 视觉表征比 CLIP + DINOv2
  组合的片段锁定预测提高 35%。
- **可借鉴点：** “世界模型 + 被试特异 readout”的迁移范式可用于
  个体 EEG 预测；状态驱动 vs 刺激驱动的分离是评估脑编码模型时
  值得借鉴的分析角度。
- **局限：** 绝对相关系数仍低（0.261），是预测性演示而非临床应用；
  数据集来源、预处理、被试构成未核实；35% 提升的对照定义以摘要
  为准，细节未核实。
- **开源资源：** 未提供（摘要中未提及数据集、代码、预注册链接，
  需查全文核实；V-JEPA 2 / CLIP / DINOv2 为公开模型）。

### 其余 9 篇精简版

- **#4 Parkinson's EEG biomarkers benchmarking：** 16 种 EEG 生物标志物
  （相位-幅值耦合、beta burst、非周期成分、复杂度等）在 3 个独立静息态
  数据集上的多数据集 benchmark，考察预处理、窗口长度、通道聚合的
  影响；非周期特征、熵/复杂度与分形指标稳健性高。局限：摘要截断，
  效应量与统计显著性细节未核实。
- **#5 CorTec BIC–BCI2000 平台：** 植入式 CorTec Brain Interchange 与
  开源 BCI2000 集成，台架表征 + 5 只犬长期在体验证 + 人体可行性演示；
  旨在降低植入式 BCI / 自适应神经调控的转化门槛。局限：摘要截断，
  具体性能数字未核实。
- **#6 EEG 融合选择性采用（VECTA）：** 把“EEG 是否改善预测”建模为
  样本级增量价值估计，用系统增益与匹配增益做分诊；在 3 个 HRC 数据集
  跨被试评估，估计增益与实际增益 Spearman 相关 0.347–0.612，
  正增益 AUROC 0.708–0.842；预算约束下减少有害融合采用。局限：HRC
  场景，迁移到临床 BCI 未核实。
- **#7 DASASS（AM-tACS 下静息 EEG 恢复）：** 递归协方差更新 + 自适应
  成分选择 + 小波多频带处理，抑制时变/频变刺激伪迹，同时保留神经
  信号的谱时空特性；与 SASS、PCA、ICA、ANC 对比。局限：摘要截断，
  NRMSE 等具体指标数字未核实。
- **#8 SQ_EMoE（P300 跨被试）：** 用深度被试识别网络的置信度作
  trial 级被试特异性代理，高置信度走被试专用专家、低置信度走通用
  专家；在两个公开 P300 数据集上 ROC-AUC 约 0.86 / 0.89，优于 pooled
  EEGNet 等基线。局限：摘要截断，22 被试全量结果细节未核实。
- **#9 Space-by-time semi-NMF：** 把神经活动分解为空间发放模式、
  时间发放模式与 trial 依赖激活系数，放松一个矩阵的非负约束以做
  基线校正，适用于单 trial 群体解码。局限：摘要截断，数据集与
  性能数字未核实。
- **#10 Riemannian Procrustes / 切空间对齐迁移：** EEG 迁移学习中
  黎曼方法比较与扩展（摘要未在本次拉取中展开，方法细节未核实，
  仅凭标题与期刊信息入选）。
- **#11 PFedHASNet：** 个性化联邦混合模拟-脉冲网络做多被试运动
  想象 EEG 解码，共享编码器 + 客户私有残差适配器与分类器；4 个公开
  MI 数据集上 18 种配置中平均 macro-F1 最高。局限：联邦细节与
  隐私保证未核实。
- **#12 EEGJev：** 单遍决策模型 + 多任务 EEG 问答 benchmark。局限：
  摘要截断，任务定义与基线数字未核实。

## 4. Feed Health（本次验证源）

RSS 类用 `adapters/rss/health.py:check_feed`（HTTP、重定向、XML、
解析成功率、最新日期）；API 类用各适配器的 `health_check`
（小查询探活）。两者不可互换——`check_feed` 对 API 端点会误判，
见下：

| 源 | 判定方式 | 结果 |
|---|---|---|
| PubMed E-utilities | adapter health_check | ok，HTTP 200 |
| arXiv API | adapter health_check | ok，HTTP 200（但大查询间歇断连，见 §1） |
| bioRxiv API | adapter health_check | ok，HTTP 200 |
| Europe PMC REST | adapter health_check | ok，HTTP 200 |
| JNE RSS | check_feed | ok，HTTP 200，10 项，最新 2026-11-27 |
| Nature 主刊 RSS | check_feed | ok，HTTP 200，75 项，最新 2026-11-27 |
| Nature Neuroscience 主题 RSS | check_feed | ok，HTTP 200，30 项 |
| Nature Neuroscience neuro.rss | check_feed | ok，HTTP 200，8 项（2026-11-30 复测） |
| Nature Neuroscience nneuro.rss | check_feed | **已失效（DEPRECATED）**：2026-11-30 复测先 303 跳转到 `idp.nature.com/authorize` 登录页，跟随后最终 404；不要再用这个地址，改用上面两个替代地址 |
| Europe PMC search RSS | check_feed（手工 curl 复测） | **HTTP 403，Cloudflare “Just a moment...” 挑战页**：端点存在，但本机云端 IP 被拦（2026-11-30 复测，与早先报告一致）；REST API 仍是支持的路径，403 不代表源已死 |
| arXiv RSS q-bio.NC / cs.AI | check_feed | HTTP 200 但 0 项（空） |

**check_feed 的误判（已确认）：** 对 PubMed einfo、arXiv API、bioRxiv
JSON、Europe PMC JSON 这 4 个 API 端点，`check_feed` 分别报
`not_xml` / `stale` / `empty`，因为它只会解析 RSS/Atom/XML，
JSON API 不在它的判定范围内。API 的健康应以 adapter `health_check`
为准；`check_feed` 只适用于真正的 RSS/Atom 源。建议后续在文档中
明确区分这两类检测。

## 5. 本次修复（通用代码，2 处）

### 5.1 EmailWorker：5 个 two_entries 测试失败 → 全部通过

- **根因：** `beautifulsoup4` 是 `Backend/requirements.txt` 已声明的依赖，
  但本机环境未安装；5 个解析器的 `_parse_html` 在 bs4 不可用时直接
  返回 `[]`，退到纯文本路径，而纯文本样本里没有期刊/日期等元数据，
  于是 `journal` 字段为空。解析逻辑本身没错，缺的是依赖 + 无回退。
- **修复（`EmailWorker/parsers/base.py` + 5 个解析器）：**
  新增 `extract_html_blocks` / `drafts_from_html_blocks`——纯标准库
  regex 回退，在 bs4 不可用时从 HTML 的 `.pubmed-result` / `.toc-article` /
  `.ieee-result` 块里提取标题、链接、`.meta`、`.abstract`，再走同一套
  `draft_from_block`（含 `split_authors_journal`）。5 个解析器
  （pubmed、elsevier_toc、ieee_alert、springer_nature_toc、wiley_toc）
  的 `_parse_html` 在 `soup is None` 时改走该回退，不再直接返回空。
  未改任何测试期望。
- **验证：** 装回 bs4 后全量 56 通过（Backend 29 + EmailWorker 27）；
  另用 monkeypatch 把 `soup_or_none` 置空模拟 bs4 缺失，5 个样本的
  journal 仍正确提取（PubMed 示例神经科学杂志、Elsevier 示例神经影像
  杂志、IEEE 示例生物医学工程汇刊、Springer/Wiley 示例神经科学杂志）。
  注意：bs4 是用 pip 安装到本机环境的，不在仓库内；仓库的修复是
  上面的回退代码，换台没装 bs4 的机器也能通过。

### 5.2 RSS/Atom 解析器：Atom 链接丢失 → 已修复

- **根因：** `Backend/adapters/rss/parser.py:_entry_to_raw` 只读 `<link>`
  元素的文本；Atom 的链接在 `href` 属性里（`<link href="..." rel="alternate"/>`），
  文本为空。于是 arXiv API 返回的每条 Atom 条目 `url=None`，
  `ArxivAdapter` 由此提取的 `arxiv_id` 也全是 None，去重用的 arXiv ID
  失效。
- **修复：** `<link>` 优先读 `href` 属性（仅 `rel` 为空或 `alternate` 时），
  RSS 的文本链接保持原行为。修复后 arXiv 拉取的 URL 与 arXiv ID
  均正常（如 `https://arxiv.org/abs/2611.34451v1`，ID `2611.34451`），
  且 OR 检索在重试后成功。
- **验证：** Backend 全量测试仍 29 通过；arXiv `all:EEG` / `cat:q-bio.NC` /
  OR 检索各 10 条均带正确 URL 与 ID。

## 6. 本次发现的其他问题 — 2026-11-30 修复后复核

以下 1–7 项在本次修复中已处理（详见 §8）；第 8–9 项因环境限制未修，如实记录。

1. **PubMed 适配器不填发表日期 → 已修：** `pubmed_adapter.py` 现解析
   `JournalIssue/PubDate`（优先）、`History` 的 epub 日期、`ArticleDate`
   （回退），缺月/日时补 1 日并在 `extra["date_precision"]` 标注
   day/month/year。回归测试 6 个（`Backend/tests/test_pubmed_date.py`）；
   真实复测 PubMed 3 条均带日期且精度为 day。
2. **RSS 适配器不填期刊名 → 已修：** `rss/parser.py` 现从条目自带的
   `<source>` 取期刊（记为 `journal_source=item_source`），否则用
   feed/channel 标题补（记为 `journal_source=feed_title`，并始终记录
   `extra["feed_title"]`，以免把聚合 feed 的标题误当成单篇文章的期刊）。
   JNE RSS 实测：条目自带 `<source>`，journal 为 Journal of Neural
   Engineering。回归测试 4 个（`Backend/tests/test_rss_journal.py`）。
   例外：arXiv 的 Atom feed 标题是查询串（`ArXiv Query: search_query=...`），
   不是期刊，`ArxivAdapter` 改为统一标 `journal="arXiv"`、
   `journal_source="preprint_server"`（有回归测试）。
3. **arXiv API 间歇断连 → 已修：** `arxiv_adapter.py` 新增
   `_get_with_retry`：RemoteDisconnected / 超时 / URLError / 429 / 503
   重试最多 3 次，指数退避 2s、4s、8s（Retry-After 优先）；`fetch`、
   `fetch_rss`、`health_check` 共用同一逻辑，单次断连不再判源失效。
   回归测试 4 个（`Backend/tests/test_arxiv_retry.py`，含断连 2 次后成功、
   持续断连 4 次后抛错）。注意：退避是秒级，只能覆盖短暂抖动；验证中
   出现过约 30 分钟后才成功的长断连，生产调度仍需更长的退避/下一轮重跑。
4. **bioRxiv 入库前未按主题过滤 → 已修：** 新增通用函数
   `ingestion/topic_filter.py`（`filter_items_by_keywords` /
   `matches_keywords`；关键词为空时不过滤；短缩写词按词边界匹配），
   `BioRxivAdapter.fetch(keywords=...)` 与 `poll_sources(keywords=...)`
   在入库前过滤。验证中的两条误报（多组学生存预测、肿瘤迁移）用该
   规则复测均被滤掉（标题+摘要里没有任何 EEG/BCI 强词）。回归测试
   5 个（`test_topic_filter.py` 3 个 + `test_biorxiv_filter.py` 2 个）。
5. **Nature Neuroscience nneuro.rss 404 → 已处理：** 2026-11-30 复测为
   303 跳转到登录页、跟随后最终 404，标记为 DEPRECATED，不再作为
   默认项；替代地址 `nature.com/subjects/neuroscience.rss`（30 项，ok）
   与 `nature.com/neuro.rss`（8 项，ok，iOS 测试用的就是它）均已复测可用。
   旧地址只在本文档里作为失效记录保留。
6. **Europe PMC search RSS → 已重测：** `europepmc.org/searchrss?query=...&mode=rss`
   2026-11-30 复测为 HTTP 403，Cloudflare “Just a moment...” 挑战页；
   端点存在，但本机云端 IP 被拦。REST API 仍是支持的路径。新增
   `europepmc_client.search_rss_url(query)`（纯地址构造，无网络调用，
   有单元测试），文档与模块注释已写明 403 不代表源已死。
7. **Feed Health 对 API 端点误判 → 已修：** `rss/health.py` 的
   `check_feed` 遇到 JSON 响应（或 JSON Content-Type）时返回
   `status="not_applicable"`（附“用 adapter health_check”的说明），
   不再报 `not_xml` / `stale` / `empty`；同时对瞬时网络错误加重试
   （1s、2s 退避，404/403 不重试）。新增 `check_source_health(source_type, source_id)`
   分发器：RSS/Atom 走 `check_feed`，API 源走各适配器的 `health_check`；
   `scheduler/tasks.py` 新增同名 Celery 任务。回归测试 6 个
   （`Backend/tests/test_feed_health_api.py`）。实测：Europe PMC REST
   的 JSON 端点 `check_feed` 现报 `not_applicable`，分发器走 adapter
   判 ok；Nature 主题 RSS 分发器判 ok（30 项）。
8. **iOS 未编译、未真机验证：** 未修。本机是 Linux 云端，无 Xcode，
   也无 iPhone；与此前状态相同。
9. **后端持续更新 + 推送未验证：** 未修。本机无 docker（`docker` 命令
   不存在，已核实），`docker compose up` 跑不起来；日报取数未接线、
   APNs 为占位，与此前状态相同。需在有 docker 的机器 / Mac 上补做。

## 7. 结论

- EEG/BCI 切口**跑通了**：免费公开源可拉取、去重有效（DOI/arXiv ID
  精确匹配去重 8 条）、分类与 12 篇日报可生成，前 3 篇可基于摘要深讲。
- **可用源（本次实测）：** PubMed、Europe PMC、arXiv API、bioRxiv API、
  JNE RSS、Nature 主刊 RSS、Nature Neuroscience 主题 RSS。
- **不可用/需替代：** Nature Neuroscience `nneuro.rss`（已失效，改用主题 RSS
  或 `neuro.rss`）、arXiv RSS（空，改用 API）、arXiv API（间歇断连，
  已加重试退避）、Europe PMC search RSS（本机云端 IP 被 403 拦，改用 REST API）。
- **修复已推：** EmailWorker 回退 + Atom 链接修复，测试 56 通过。
  扩到全学科时，同一套流程（公开源拉取 → 去重 → 通用簇分类 → 日报）
  不需改架构，只需换检索词与主题 RSS；bioRxiv 类全量接口需先按主题
  过滤再入库。

## 8. 2026-11-30 修复汇总（§6 的 1–7 项）

- 改动文件：`Backend/adapters/pubmed/pubmed_adapter.py`、
  `Backend/adapters/rss/parser.py`、`Backend/adapters/rss/health.py`、
  `Backend/adapters/base.py`、`Backend/adapters/arxiv/arxiv_adapter.py`、
  `Backend/adapters/biorxiv_medrxiv/biorxiv_adapter.py`、
  `Backend/adapters/europepmc/europepmc_client.py`、
  `Backend/ingestion/scheduler.py`、`Backend/scheduler/tasks.py`，
  新增 `Backend/ingestion/topic_filter.py`，新增回归测试 5 个文件共 25 个
  测试（`test_pubmed_date.py` 6、`test_rss_journal.py` 4、
  `test_arxiv_retry.py` 4、`test_topic_filter.py` 3、
  `test_biorxiv_filter.py` 2、`test_feed_health_api.py` 6）。
- 测试结果：Backend 54 通过、EmailWorker 27 通过，**合计 81 通过、0 失败**
  （本机需 `PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest`
  跑，因 pytest/bs4 是 pip `--user` 装到用户目录的，不在系统 Python 路径里）。
- 真实复测（2026-11-30）：PubMed 3 条日期齐全（day 精度）；JNE RSS 2 条
  journal 为 Journal of Neural Engineering；arXiv 实时拉取 1 条 ID/URL/
  journal 正常；Europe PMC JSON 端点 `check_feed` 报 `not_applicable`，
  分发器判 ok；Nature 主题 RSS 分发器判 ok（30 项）。
- 仍未修（环境限制）：iOS 编译/真机、docker compose、APNs 推送、日报取数
  接线——见 §6 第 8–9 项。
