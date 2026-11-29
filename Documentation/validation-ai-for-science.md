# ScholarFeed 验证报告：AI for Science 切口（2026-11-30）

> 定位说明：这是通用产品的**第二个验证切口**，不是产品默认值。
> 架构保持通用、出厂保持空状态；AI for Science 仅作为继 EEG/BCI 之后
> 第二个跑通订阅—聚合—去重—过滤—日报全流程的测试方向，验证通过后
> 再挑一个远离生物医学的学科证明通用性。本报告只写方法、数量、成功率，
> 不含任何个人订阅清单。

验证日期：2026-11-30。窗口：以当日为基准，优先取最近 7–14 天的最新论文；
arXiv / OpenAlex / Semantic Scholar / Crossref 检索本身按相关性返回，
个别条目较旧，已在日报中按日期排序并标注。

只用免费公开源：arXiv API / RSS、OpenAlex、Semantic Scholar、Crossref、
Nature / Nature Machine Intelligence / Science 公开 RSS。未用任何付费 API、
机构账号、学校邮箱、CNKI、Cloudflare 域名、Apple 开发者账号。
EEG/BCI 切口见 `validation-eeg-bci.md`。

## 1. 真实拉取结果

| 来源 | 调用方式 | 返回篇数 | 状态 |
|---|---|---|---|
| arXiv：`all:"AI for Science" OR all:"scientific discovery" OR all:"agentic AI"` | arXiv API（Atom） | 20 | ok |
| arXiv：`all:"foundation model" AND all:science` | arXiv API（Atom） | 15 | ok |
| arXiv：`cat:cs.AI` | arXiv API（Atom） | 15 | ok |
| arXiv：`cat:cs.LG` | arXiv API（Atom） | 15 | ok |
| arXiv：`all:"EEG foundation model" OR all:"neural decoding" OR all:"brain decoding"`（与 BCI 重叠） | arXiv API（Atom） | 10 | ok |
| arXiv RSS：cs.AI | rss.arxiv.org/rss/cs.AI | 0 | HTTP 200 但 0 项（空，与 EEG 切口复现一致） |
| arXiv RSS：cs.LG | rss.arxiv.org/rss/cs.LG | 0 | HTTP 200 但 0 项（空） |
| OpenAlex："AI for Science" | api.openalex.org/works?search= | 0 | **HTTP 429（见下）** |
| OpenAlex："agentic AI scientific discovery" | 同上 | 0 | **HTTP 429（见下）** |
| Semantic Scholar："AI for Science" | Graph API paper/search | 0 | **HTTP 429（见下）** |
| Semantic Scholar："scientific discovery agent" | 同上 | 0 | **HTTP 429（见下）** |
| Crossref："AI for Science" | api.crossref.org/works?query= | 10 | ok，但内容不可用（见 §2） |
| Nature Machine Intelligence RSS | nature.com/natmachintell.rss | 8 | ok，最新 2026-11-27 |
| Nature 主刊 RSS | nature.com/nature.rss | 20（取前 20，源共 75 项） | ok，最新 2026-11-27 |
| Science RSS | science.org/rss/news_current.xml | 10 | ok，最新未标注日期（OK_UNDATED） |

合计原始池：123 条。**本次 arXiv API 全程稳定**，5 次调用无断连（EEG 切口
时曾间歇断连，本轮未复现；重试逻辑仍在，见上次修复）。

**OpenAlex 与 Semantic Scholar 连续 429（实测记录）：** 首次拉取 4 次调用
全部 429；等待 300 秒后重试，4 次仍全部 429。两家都是未登录匿名调用，
本机为共享云端 IP，配额由该 IP 上所有用户共享。结论：不是查询写错，
也不是单次抖动，而是**本机出口 IP 的匿名配额已耗尽**。OpenAlex 的
`mailto` 参数与 Semantic Scholar 的 API Key 是已知的缓解方式（均为可选
增强，不作为产品前置条件）；生产部署应走带 mailto / Key 的调用，或换
出口网络。两家在代码里已有降级逻辑（OpenAlex 只作元数据补全，配额耗尽
时返回空字典不抛错），本次验证的其余来源不受影响。

**Crossref 返回内容不可用：** 10 条里混有 2121 年、2065 年的记录（发表
日期 2121-10-01 等），期刊多为与查询无关的低相关刊物，摘要还带原始
JATS 标签（`<jats:p>`）。`from-pub-date` 过滤未按预期生效。结论：
Crossref 的自由文本 `query` 不适合直接做主题发现源，至少要加日期合理
性检查与摘要清洗（本次已修，见 §6），且主题发现应以 arXiv / OpenAlex /
Semantic Scholar 的检索为主，Crossref 只作 DOI 元数据补全。

## 2. 全流程：去重—主题过滤—分类—日报

- **去重：** 123 条原始 → 115 条唯一，去除 8 条重复。全部是 arXiv
  跨检索的同一篇预印本（DOI 或 arXiv ID 精确匹配），无跨库重复。
  预印本与正式发表版按 `PaperVersion` 关联、不合并删除（本次池中未出现
  同题预印本—正式版配对，故无关联实例）。
- **去重误合并（真问题，已修，见 §6）：** 两篇 Nature Machine Intelligence
  蛋白质论文（DOI `.../s42256-026-01330-9` 与 `.../s42256-026-01329-2`，
  作者完全不同）在第一轮被标题相似度 88 + 同年合并成一条。根因是旧
  规则“标题相似 ≥85 且同年”即可判重。已修为：双方都有 DOI/PMID/arXiv ID
  且不一致时永不合并；标题相似路径必须有作者重叠，或相似度 ≥95。
  修复后两篇均保留在池中。
- **主题过滤：** 用通用函数 `filter_items_by_keywords`（调用方传关键词，
  不写死学科），关键词为空时不过滤。按源统计 kept/total：arXiv 查询类
  19/20、15/15、9/10；arXiv 分类拉取 cs.AI 10/14、cs.LG 5/8（分类拉取噪
  音明显高于查询拉取）；Crossref 0/10（全部被滤掉，见上）；NatMI 5/8；
  Nature 主刊 1/20；Science 0/10。过滤后相关池 64 条。
- **过滤漏网（真问题，已记录）：** NatMI 的《Enabling lab autonomy with
  reward functions and executable workflows》第一轮被滤掉——标题里没有
  过滤词表中的任何词，且 RSS 条目无摘要。已把 "lab autonomy /
  autonomous lab / self-driving lab / inverse design / materials design"
  补进本次验证的调用方关键词表（产品里的过滤函数本身是通用的，调用方
  传什么词就按什么词过滤）。教训：期刊 RSS 无摘要时，标题词表必须覆盖
  该方向的惯用短语，否则会漏掉核心论文。
- **分类：** 5 个通用簇。64 条相关池中 artificial_intelligence 37、
  neuroscience 19、signal_methods 1、hardware 1、clinical 1。neuroscience
  命中高是因为本次有 EEG 重叠检索，不是独立的主题分布证据。
- **排序：** 本次改用主题强度排序。上一轮只按新近 + DOI + 摘要排，
  会把跑题的 cs.AI 分类拉取（如海事感知）顶到前面；本轮强短语
  （AI for Science、foundation model、scientific discovery、agentic AI、
  physics-informed 等）在标题中计 2 分、摘要中计 1 分，再叠加新近、
  DOI、期刊加分。排序后前 3 名均为 EEG 基础模型 + 物理信息方向，
  与切口重叠方向一致。
- **Nature / Science 综合 RSS 的局限：** Nature 主刊 20 条里只有 1 条通过
  过滤，且是一篇 Author Correction（标题含 artificial intelligence），
  不是正文研究；Science 10 条 0 条通过。综合刊 RSS 适合做“扫一眼”，
  不适合直接进主题日报；主题日报应以查询检索 + 专业刊 RSS 为主。

### 验证日报（12 篇，2026-11-30）

前 3 篇标 ★ 值得精读并做深讲（见 §3）；其余为精简版。摘要均来自各源
API / RSS 返回的摘要原文；NatMI 的 RSS 条目无摘要，Crossref 按 DOI 查
询也只补到其中 1 篇（MatInvent）的摘要，其余 3 篇 NatMI 摘要写“未提供，
RSS 与 Crossref 均未返回摘要，需打开原文核实”，不编内容。arXiv 摘要
在拉取时截断于 1500 字符，深讲用的 3 篇已另行拉取完整摘要核实。

| # | 论文 | 来源 / 日期 | DOI / ID |
|---|---|---|---|
| ★1 | PhyMind: Physics-Informed Masked Autoencoding for EEG Foundation Models | arXiv / 2026-11-21 | arXiv:2611.28856 |
| ★2 | EEG Decoding in Context: A Framework for Tuning-Free EEG Foundation Models | arXiv / 2026-11-23 | arXiv:2611.31171 |
| ★3 | Accelerating inverse materials design using generative diffusion models with reinforcement learning（MatInvent） | Nat. Mach. Intell. / 2026-11-26 | 10.1038/s42256-026-01334-5 |
| 4 | Layer-Readout Interfaces in EEG Foundation Models: Predictive Accessibility and Cross-Dataset Transfer | arXiv / 2026-11-23 | arXiv:2611.31320 |
| 5 | A long-context generative foundation model for versatile RNA design | Nat. Mach. Intell. / 2026-11-27 | 10.1038/s42256-026-01321-w |
| 6 | Generating proteins with computationally predicted functions and multiple states via multimodal diffusion | Nat. Mach. Intell. / 2026-11-27 | 10.1038/s42256-026-01329-2 |
| 7 | Enabling lab autonomy with reward functions and executable workflows | Nat. Mach. Intell. / 2026-11-20 | 10.1038/s42256-026-01339-0 |
| 8 | DED-Agent: An agentic AI method for autonomous thermal simulation model development and calibration in laser directed energy deposition | arXiv / 2026-11-24 | arXiv:2611.32822 |
| 9 | A gene informed benchmark for BioScoring of pathology foundation models（BioScore） | arXiv / 2026-11-25 | arXiv:2611.34930 |
| 10 | Enhancing Maritime Domain Awareness using Latent Space Representations（TerraMind 地理空间基础模型） | arXiv / 2026-11-25 | arXiv:2611.34899，DOI 10.1117/12.3116838 |
| 11 | Most of the Way There: Turning a Strong Video Prior into an Action-Conditioned World Model | arXiv / 2026-11-25 | arXiv:2611.34435 |
| 12 | A Cognitive Agentic AI Framework for Interactive Process Analysis and Optimization（CAAF） | arXiv / 2026-11-20 | arXiv:2611.27725 |

广度检查：12 篇覆盖 EEG 基础模型（3 篇，#1/#2/#4）、材料与生命科学
（#3/#5/#6）、实验室自动化与智能体（#7/#8/#12）、生物医学基础模型
（#9）、地球观测与世界模型（#10/#11）。EEG 占 3 篇，体现与 BCI 切口的
重叠，但日报不是全 EEG。

## 3. 前 3 篇深讲（基于完整摘要，未核实全文）

> 通则：以下深讲只依据各源返回的摘要原文（#1/#2 为 arXiv 完整摘要，
> #3 为 Crossref 按 DOI 查到的完整摘要）；凡摘要没写的方法细节、数据
> 规模、代码/数据链接，均写“未核实/未提供”，不编链接、不推测数字。

### ★1 PhyMind: Physics-Informed Masked Autoencoding for EEG Foundation Models

- **研究问题与逻辑链：** EEG 基础模型几乎全用自由形式解码器的掩码重建
  预训练，偶尔加手工谱目标（如 MANAS-2）。问题是：把解码器换成 EEG
  的生成式前向模型会怎样？逻辑链是：掩码编码器不变 → 解码器必须用
  68 个皮层区的阻尼随机振子 + 非周期 Ornstein-Uhlenbeck 过程、经固定
  边界元导联场投影到该记录的导联排布，来解释被掩码的信号 → 编码器
  token 被迫带上物理上可解释的谱结构。
- **方法（摘要所述）：** 标准掩码 Transformer 编码器；训练目标组合掩码
  重建、Whittle 谱似然、振子动力学残差、最小范数源先验、带惩罚的神
  经残差。对照实验固定编码器、数据、步数与随机种子，只换解码器目标。
- **结果（摘要所述）：** token 级谱探针（幅度归一化目标）平均 R² 在三个
  数据集上为 0.67/0.77/0.77，远高于掩码自编码器（0.24/0.50/0.50）与
  MANAS-2 目标（0.48/0.67/0.66），接近已发布的 92.8M 参数 MANAS-2
  （0.71/0.81/0.80）。下游增益在对照设定下较小：四任务平均平衡准确率
  冻结 56.6 vs 53.8（MAE），微调 63.8 vs 62.7。物理解码器的区级特征使
  冻结四分类运动想象准确率提高 7–14 个百分点；7.2M 参数模型在 3k 小时
  开放 EEG 上预训练，冻结特征与已发布 MANAS-2 相当（63.0 vs 61.6），
  全量微调后 MANAS-2 仍更好（66.8 vs 65.4）。
- **可借鉴点：** “物理前向模型当解码器”可作为基础模型预训练目标的
  通用模板，不只适用于 EEG；谱可解码性探针是比下游准确率更敏感的
  表示质量指标。
- **局限：** 下游增益小；推断出的源没有复现经典逆解在运动想象中的
  偏侧化，作者明确表示不主张解剖学可解释性；三数据集、对照设定下的
  结论，推广性未核实。
- **开源资源：** 代码与权重已发布（摘要原文 "Code and weights are
  released"），具体链接未核实（摘要未给链接，需查原文）。

### ★2 EEG Decoding in Context: A Framework for Tuning-Free EEG Foundation Models

- **研究问题与逻辑链：** EEG 基础模型下游仍需任务专用解码器、梯度
  适配与验证集选模型。问题是：能不能不更新参数，只用带标签的 EEG
  记录当上下文来定义解码任务？逻辑链是：上下文构建决定信噪比与
  时空结构暴露 → 合适的上下文 + 冻结的通用上下文内预测器 + 按度量
  给下游任务匹配上下文表示 → 无需参数更新与验证集选模型。
- **方法（摘要所述）：** 先把原始 EEG 特征配通用预训练上下文内预测器
  直接做，效果有限且不稳定、跨范式泛化差；再引入 EEG 专用的上下文
  构建（提升有效信噪比、暴露时空结构）与基于度量的上下文自适应机制，
  为每个下游任务匹配合适的上下文表示。
- **结果（摘要所述）：** 在 10 个数据集、7 种 EEG 解码范式上，平均
  BAcc 在 11 个专用与微调基线中最高，且无任务专用参数更新、无基于
  验证集的模型选择。**摘要未给出具体 BAcc 数值**，只给排名结论，
  数值未核实。
- **可借鉴点：** “上下文即适配”可作为基础模型免调范式的模板；上下文
  构建（而非预测器本身）是跨范式泛化的关键变量。
- **局限：** 摘要未给数值、未给各范式分项结果、未给上下文规模与
  失败模式；免调的代价（推理成本、上下文长度限制）未核实。
- **开源资源：** 未提供（摘要未提及代码、数据、预注册，需查原文核实）。

### ★3 Accelerating inverse materials design using generative diffusion models with reinforcement learning（MatInvent）

- **研究问题与逻辑链：** 扩散模型可直接生成具有目标性质的新结构，
  但条件生成类方法需要昂贵的大量标签数据（>10,000），且适应性差。
  问题是：能不能用强化学习直接优化扩散模型做目标导向的晶体生成？
  逻辑链是：把等变去噪表述为多步决策问题 → 策略梯度 + 奖励加权
  KL 正则优化 → 以远少于条件生成的数据量达到目标性质。
- **方法（摘要所述）：** MatInvent 强化学习工作流：等变去噪作多步
  决策，策略梯度 + 奖励加权 KL 正则化，含经验回放与多样性过滤。
- **结果（摘要所述）：** 单目标设计在 60 次迭代内（约 1,000 次性质
  评估）快速收敛到目标值，覆盖电子、磁性、力学、热学与物理化学性
  质；多目标冲突任务中成功提出低供应链风险磁体与高 κ 电介质；与
  最先进方法相比，在指定性质约束下生成性能相当或更优，同时显著
  降低性质计算需求。兼容多种扩散模型架构与性质约束。
- **可借鉴点：** “扩散生成 + RL 优化”可作为逆向设计的通用工作流；
  性质评估次数（~1,000）是比准确率更实在的效率指标。
- **局限：** 摘要未给与基线的逐项数值对比、未给生成结构的实验验证
  情况、未给失败率与多样性度量；“显著降低”无具体倍数，未核实。
- **开源资源：** 未提供（摘要未提及代码、数据、预注册，需查原文核实）。

## 4. 其余 9 篇精简版（基于摘要，1–2 句）

- **#4 Layer-Readout Interfaces in EEG Foundation Models：** 改进末层
  读出可大幅恢复预测性能，但冻结提取时中间层仍占优；一个数据集上
  选出的层在另一数据集上仍有用，源端选出的紧凑任务方向在迁移后
  仍保留预测价值，减少目标端逐层搜索。
- **#5 RNA 设计长上下文生成基础模型（NatMI）：** 标题所示为长上下文
  生成式基础模型做通用 RNA 设计；摘要未提供，需打开原文核实。
- **#6 多模态扩散生成具有计算预测功能与多状态的蛋白质（NatMI）：**
  标题所示为多模态扩散生成蛋白质；摘要未提供，需打开原文核实。
- **#7 实验室自主化（NatMI）：** 标题所示为用奖励函数与可执行工作流
  实现实验室自主化；摘要未提供，需打开原文核实。
- **#8 DED-Agent：** 激光定向能量沉积中，工艺参数组合达 10^4–10^6
  量级，人工用有限元热模型逐个标定不可行；智能体方法自主完成热
  仿真模型的建立与标定。
- **#9 BioScore：** 病理基础模型常用下游任务分数比较，但看不出模型
  学到了什么生物学；BioScore 用同组织空间转录组作参考，量化图像
  编码器捕捉细胞身份的程度，稀疏自编码器拆分 patch 嵌入再聚类。
- **#10 TerraMind 海事感知：** 地球观测嵌入直接用于海事域感知，在
  压缩潜空间上操作而非原始 Sentinel-1 影像，缓解数据重力瓶颈。
- **#11 视频先验转行动条件世界模型：** 视频生成器语义合理但不保证
  动作的物理后果；行动条件世界模型旨在模拟世界对机器人动作的响应，
  实现无需昂贵真实 rollout 的策略评估与改进。
- **#12 CAAF：** 复杂多变量过程分析需协调仿真、结构化数据、机器学习、
  优化与文献，且工具彼此断开；认知智能体框架用自然语言提示在既定
  流程表内做交互式、迭代式过程研究。

## 5. Feed Health（本次用到的 AI 源）

RSS 走 `check_feed`，API 走各适配器 `health_check`（分发器
`check_source_health`，两者不可互换）：

| 源 | 方式 | 结果 |
|---|---|---|
| arXiv API | adapter health_check（小查询） | ok，200 |
| OpenAlex | adapter health_check | **error，HTTP 429**（匿名配额耗尽，见 §1） |
| Semantic Scholar | adapter health_check | **error，HTTP 429**（同上） |
| Crossref | adapter health_check | ok，200（端点通，但查询内容质量见 §1/§2） |
| Nature Machine Intelligence RSS | check_feed | ok，8 项，最新 2026-11-27 |
| Nature 主刊 RSS | check_feed | ok，75 项，最新 2026-11-27 |
| Science RSS | check_feed | ok，10 项，未标注日期（OK_UNDATED） |
| arXiv RSS cs.AI / cs.LG | check_feed | **empty，HTTP 200 但 0 项**（EEG 切口已复现，arXiv 方向应走 API） |

## 6. 本次修的通用代码问题（2 项，已推 GitHub）

1. **去重误合并（`Backend/deduplication/dedup.py`）：** 双方都有
   DOI/PMID/arXiv ID 且不一致时永不合并；标题相似路径必须有作者
   重叠，或相似度 ≥95。回归测试 2 个
   （`Backend/tests/test_title_similarity.py`，蛋白论文实测用例）。
2. **Crossref 日期与摘要清洗（`Backend/adapters/crossref/crossref_client.py`）：**
   `works_to_raw` 丢弃发表年份 > 当年+1 或 <1900 的记录，并去掉摘要
   里的 JATS 标签。回归测试 1 个
   （`Backend/tests/test_crossref_backoff.py`，2121 年记录 + JATS 摘要）。
3. **测试：** 全量 **84 通过、0 失败**（Backend 57 + EmailWorker 27；
   原来 81 个，新增 3 个回归测试）。本机需
   `PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest`。

## 7. 没跑通 / 未修的（诚实清单）

- OpenAlex / Semantic Scholar 匿名调用在本机共享 IP 下 429（§1）：
  需 mailto / API Key 或换出口网络，均为可选增强，不作为前置条件。
- arXiv RSS 空（§5）：HTTP 200 但 0 项，两轮验证均复现，arXiv 方向
  走 API。
- Crossref 自由文本查询内容质量差（§1）：即使加了日期检查，主题
  发现仍不应用它；只作 DOI 元数据补全。
- NatMI / 期刊 RSS 无摘要：日报里 4 篇 NatMI 只有标题 + DOI，Crossref
  按 DOI 只补到 1 篇摘要；期刊 RSS 方向的深讲需另行取全文或 DOI 补全。
- 综合刊 RSS（Nature / Science）进主题日报噪音大，且会混入更正、
  新闻类条目；主题日报以查询检索 + 专业刊 RSS 为主。
- iOS 未编译、未真机验证；后端持续更新 + 推送未验证（docker 未跑、
  APNs 占位）——与此前状态相同。
- 摘要截断于 1500 字符：深讲中凡摘要未给的方法细节、数据规模、
  代码/数据链接均写“未核实/未提供”，未编任何链接。

## 8. 结论

AI for Science 切口跑通：123 条原始 → 115 条唯一 → 64 条相关 → 12 篇
日报，覆盖 EEG 基础模型、材料与生命科学、实验室自动化与智能体、
生物医学基础模型、地球观测与世界模型，广度与 EEG/BCI 切口明显不同，
同一套订阅—去重—过滤—分类—日报流程无需改学科默认值即可跑通。
下一步按既定路线挑一个远离生物医学的学科（候选物理 / 量子）验证
通用性。
