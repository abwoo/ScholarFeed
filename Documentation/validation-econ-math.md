# ScholarFeed 验证报告：经济 + 数学切口（2026-11-30）

> 定位说明：这是通用产品的**第三个验证切口**，也是第一个远离生物医学的
> 远端验证，不是产品默认值。架构保持通用、出厂保持空状态；经济 / 数学
> 仅作为测试方向，用来检验同一套订阅—聚合—去重—过滤—日报流程换到
> 完全不相关的学科能不能跑通。**本轮验证重点是流程通用性，不是领域
> 专业判断**——报告作者不作经济 / 数学的专业评价，只记录流程跑通与
> 否、数量与失败原因。本报告只写方法、数量、成功率与分类缺口，不含
> 任何个人订阅清单。
>
> 前两轮见 `validation-eeg-bci.md`（EEG/BCI）、`validation-ai-for-science.md`
> （AI for Science）。

验证日期：2026-11-30。窗口：arXiv 按提交日期倒序取最近提交（2026-11-22
至 2026-11-25）；NBER RSS 取最近 20 条（源本身不带日期，见 §5）。

只用免费公开源：arXiv API / RSS、NBER 公开 RSS、OpenAlex、Semantic Scholar。
未用任何付费 API、机构账号、学校邮箱、CNKI、Cloudflare 域名、Apple 开发者
账号。Crossref 本轮未用作主题发现源（上轮已证实自由文本查询质量差），只
在需要时作 DOI 元数据补全——本轮日报 12 篇全部是 arXiv 预印本、无 DOI，
故未实际调用。

## 1. 真实拉取结果

| 来源 | 调用方式 | 返回篇数 | 状态 |
|---|---|---|---|
| arXiv：`all:"econometrics" OR all:"causal inference" OR all:"mechanism design"` | arXiv API（Atom） | 20 | ok |
| arXiv：`cat:econ.EM` | arXiv API | 15 | ok |
| arXiv：`cat:econ.TH OR cat:q-fin.EC` | arXiv API | 15 | ok |
| arXiv：`all:"stochastic optimization" OR all:"optimal transport" OR all:"random matrix"` | arXiv API | 20 | ok |
| arXiv：`cat:math.OC` | arXiv API | 15 | ok |
| arXiv：`cat:math.PR OR cat:math.ST` | arXiv API | 15 | ok |
| arXiv RSS：econ.EM | rss.arxiv.org/rss/econ.EM | 0 | HTTP 200 但 0 项（空） |
| arXiv RSS：math.OC | rss.arxiv.org/rss/math.OC | 0 | HTTP 200 但 0 项（空） |
| OpenAlex："econometrics causal inference" | api.openalex.org/works?search= | 0 | **HTTP 429**（见下） |
| Semantic Scholar："stochastic optimization optimal transport" | Graph API paper/search | 0 | **HTTP 429**（见下） |
| NBER Working Papers RSS | www.nber.org/rss/new.xml（301 跳转至 back.nber.org/rss/new.xml） | 20 | ok（无日期，见 §5） |
| RePEc NEP（猜测地址 `/n/nep-all.rss`、`/n/nep-edu.rss`） | RSS | 0 | **HTTP 404**（地址猜错，未找到可用地址） |
| AMS 期刊 RSS（`ams.org/journals/rss`） | RSS | 0 | **HTTP 403** |
| Oxford QJE RSS（猜测地址） | RSS | 0 | **HTTP 403** |
| AEA AER RSS（猜测地址） | RSS | 0 | **HTTP 404** |

合计原始池：120 条（arXiv API 100 条 + NBER RSS 20 条）。**arXiv API 本轮
全程稳定，6 次调用 0 断连**（EEG 切口时曾间歇断连，本轮未复现；重试逻辑
仍在）。arXiv RSS 空是第三轮连续复现（EEG/BCI、AI for Science、经济/数学
均如此），结论：arXiv 方向应走 API，不应依赖 RSS。

**OpenAlex / Semantic Scholar 429（实测记录）：** 本轮各尝试 1 次，均为
429。AI for Science 轮已证实：等待 300 秒后重试仍全 429，是本机共享云端
IP 的匿名配额耗尽，不是查询写错也不是单次抖动。缓解方式是 `mailto` /
API Key 或换出口网络（均为可选增强，不作前置条件）。

**候选期刊 RSS 全部不可用：** RePEc、AMS、QJE、AER 的 RSS 地址或是猜测
的（404，地址本身可能就不存在），或是 403 被拦。唯一可用的经济学期刊
外 RSS 是 NBER 工作论文 RSS（跳转后 200，20 条）。结论：经济 / 数学的
免费期刊 RSS 覆盖远不如生物医学（Nature / Science / 期刊 RSS 丰富），
该方向的验证基本依赖 arXiv API + NBER。

## 2. 全流程：去重—主题过滤—分类—日报

- **去重：** 120 条原始 → 107 条唯一，去除 13 条，全部是 arXiv 跨检索 /
  跨分类的同一篇预印本（arXiv ID 精确匹配）。无跨库重复（NBER 与 arXiv
  无重叠）。预印本—正式版无配对实例，故无版本关联实例。
- **主题过滤：** 用通用函数 `filter_items_by_keywords`（调用方传经济 /
  数学关键词，不写死学科）。按源 kept/total：arXiv 经济检索 19/20、
  econ.EM 6/6、econ.TH/q-fin 11/13；arXiv 数学检索 20/20、math.OC 9/14、
  math.PR/ST 11/14；NBER 16/20。过滤后相关池 92 条。
  - 正确剔除的例子：经济检索里混入的“灵巧机械手遥操作”综述（arXiv
    自由文本检索的噪音）。
  - **过滤漏网（真问题，已记录）：** 关键词过滤对经济 / 数学的召回明显
    不足。漏掉的包括："False Positives and Innovation Incentives:
    Contracting for Noisy Experimentation"（"contracting" 对不上关键词
    "contract theory"）、"Contests versus Contracts in Innovation
    Procurement"、"Mean field game value multifunction"（"game" 单独不
    在词表里）、NBER 的 "How AI Impacts the Quest for Knowledge: Evidence
    from AlphaFold2"、"Are Revealed Preferences All You Need for AI
    Alignment?"、"Mortality Effects of the 2025 US Aid Freeze"（NBER 本
    身就是经济学来源，按标题/摘要词过滤会把来源层面已确定的经济学论文
    滤掉）；纯数学的短标题也漏："Exponential integrability of SLE
    Minkowski content"、"Limit laws for Siegel theta sums"、"Discotic
    columnar phase…"（标题术语缩写，词表覆盖不到）。教训：按来源已确定
    主题的拉取（如 NBER、学科分类拉取）不应再用同一套严格标题/摘要词
    过滤，或过滤词表需按学科惯用缩写扩展；本轮未因此改过滤函数本身，
    因为这是调用方词表问题，不是函数 bug。
- **分类缺口（本轮最关键的发现）：** 5 个通用簇（neuroscience、
  artificial_intelligence、signal_methods、clinical、hardware）对经济 /
  数学基本不覆盖。92 条相关池中：artificial_intelligence 11、
  neuroscience 12、clinical 1、hardware 1，**72 条（78%）没有任何簇**。
  而命中的 12 条 "neuroscience" 经抽查是子串误判（"neural network"、
  "cognitive"、"quantum cognition" 中的子串），不是真的神经科学内容；
  11 条 "artificial_intelligence" 也是 "machine learning" / "neural
  network" 子串命中。结论：**分类器是按 EEG/BCI/AI 时代的 5 个簇写的，
  换学科就失效；通用产品需要“无预设学科的分类”——要么簇由用户自定
  义，要么分类改走无监督/按来源学科标签，而不是靠这 5 个硬编码簇。**
  本轮未改分类器（那是产品决策，不是验证中的 bug 修复），缺口如实
  记录在这里。
- **分轨：** 用调用方关键词集把相关池标为 econ / math / 两者重叠：
  econ 36、math 29（仅数学）、econ+math 27。重叠 27 条是真实的方法重叠
  （因果推断、最优传输、随机优化横跨两轨），不是标注错误。
- **排序：** 主题强度优先（强短语标题 2 分、摘要 1 分）+ 新近 + DOI +
  摘要完整度。NBER 条目因无日期、无 DOI，排序分偏低，16 条通过过滤
  的 NBER 论文无一篇进入前 12——这是评分规则对无日期 RSS 的系统性
  不利，不是内容质量判断，已记录。
- **摘要截断：** 拉取时摘要截断于 1500 字符；前 3 篇深讲用的摘要是另行
  用 `id_list` 拉取的完整摘要（1174 / 1073 / 1693 字符）；其余 9 篇为
  精简版，凡摘要未给的细节一律写“未核实”，不编链接。无全文阅读。

### 验证日报（12 篇，2026-11-30，经济 6 篇 + 数学 6 篇）

前 3 篇标 ★ 值得精读并做深讲（见 §3；至少 1 篇经济、1 篇数学）；
其余为精简版。全部是 arXiv 预印本（无 DOI），日期为 arXiv 提交日。

| # | 论文 | 来源 / 日期 | ID |
|---|---|---|---|
| ★1 | Design-based causal inference for ROC curves | arXiv / 2026-11-25 | arXiv:2611.34057 |
| 2 | Adaptive confidence bands for a continuous treatment effect curve under shape constraints | arXiv / 2026-11-24 | arXiv:2611.33440 |
| 3 | Addressing Missing Exposures in Causal Inference: A Practical Guide | arXiv / 2026-11-24 | arXiv:2611.33336 |
| 4 | B-SLIM: BART Sparse Linear Interactions Model for Heterogeneous Treatment Effects | arXiv / 2026-11-24 | arXiv:2611.33246 |
| ★5 | Spurious Information in Large Markets: Random Matrix Laws for Entropy, Mutual Information and the Value of Information | arXiv / 2026-11-23 | arXiv:2611.30998 |
| 6 | The Monge Optimal Transport Barycenter Problem with Adaptive Features | arXiv / 2026-11-25 | arXiv:2611.34494 |
| ★7 | Spectral Optimal Transport for Dynamics-Aware Sign Language Generation | arXiv / 2026-11-25 | arXiv:2611.33818 |
| 8 | Mirror flow for semimartingale optimal transport | arXiv / 2026-11-24 | arXiv:2611.32785 |
| 9 | NABLA: A Noise-Adaptive Blockwise Left-Right Preconditioning Algorithm for Stochastic Optimization | arXiv / 2026-11-24 | arXiv:2611.32781 |
| 10 | Stochastic Optimization for Switch-System Identification under Errors-in-Variables | arXiv / 2026-11-24 | arXiv:2611.33545 |
| 11 | RMT${}_2$: Random Spectral Correlations for CFT${}_2$ and AdS${}_3$ Gravity | arXiv / 2026-11-24 | arXiv:2611.33291 |
| 12 | Global Convergence of Second-Order Methods for Physics-Informed Neural Networks in the Overparameterized Limit | arXiv / 2026-11-25 | arXiv:2611.34452 |

说明：前 6 篇按经济轨排序（含 4 篇 econ+math 重叠），后 6 篇按数学轨
排序；★1 为经济，★7 为数学，★5 为经济+数学桥梁。广度：因果推断
（#1–#4）、金融随机矩阵（#5）、最优传输（#6–#8）、随机优化（#9–
#10）、随机矩阵与物理（#11）、物理信息神经网络（#12）。

## 3. 前 3 篇深讲（基于完整摘要；未读全文）

### ★1 Design-based causal inference for ROC curves（经济）
Bufan Li, Haoyang Yu；arXiv:2611.34057；2026-11-25。

- **研究问题与逻辑链：** 随机实验里的因果推断传统上只关注平均处理效应
  （ATE），但比较处理组与对照组的潜在结果分布本身常常更有意义。本文
  在完全随机化下，用不依赖结果模型的设计式（design-based）框架研究
  ROC 曲线——衡量处理组结果超过对照组各上分位数的比例。
- **方法深讲：** 提出仅依赖合并结果秩（pooled outcome ranks）的估计量，
  证明其渐近正态性，构造保守方差估计与置信区间；对 ROC 估计量直接做
  协变量调整，保持目标 estimand 不变，同时渐近方差不大于未调整估计量；
  进一步在分位数水平的内区间上构造同时置信带，并把逐点推断扩展到对照
  分布的极端上尾，两处扩展都兼容协变量调整。
- **可借鉴点：** 不依赖结果模型的秩方法、协变量调整不改变目标量且不增大
  方差的构造思路；同时置信带与极端尾部扩展的处理方式。
- **局限：** 摘要未给任何数值（模拟的覆盖率、区间宽度、应用实验的效应
  量均未提供）；极端尾部与协变量调整的细节、适用条件未核实；代码/数据
  未提供。应用部分称用了“大规模在线学习实验”，规模与结果未核实。

### ★7 Spectral Optimal Transport for Dynamics-Aware Sign Language Generation（数学）
Nabeela Khan, Bowen Wu, Runwu Shi, Hanlong Li, Benjamin Yen,
Carlos Toshinori Ishi, Kazuhiro Nakadai；arXiv:2611.33818；2026-11-25。

- **研究问题与逻辑链：** 手语生成（SLG）把口语文本转为姿态序列。基于流
  的最优传输（OT）模型已是强基线，能处理文本到手语的一对多映射。理论
  上分类器无关引导（CFG）能进一步增强语义对齐，但它的训练同时包含条
  件与无条件训练，与姿态空间 OT 相矛盾，会降低生成质量；条件 dropout
  下，一个噪声样本可能配上动力学不兼容的目标动作，干扰有文本条件时的
  语义引导。
- **方法深讲：** 提出谱最优传输（Spectral Optimal Transport, SOT），在
  姿态空间代价中加入谱特征距离，把耦合权重推向目标动作的时频结构，从
  而改善 CFG 下的表现。
- **可借鉴点：** 用谱（时频）特征修正 OT 耦合代价的思路；把“动力学不兼
  容”这一失败模式显式建模并针对性修正。
- **局限：** 摘要只说“定量与定性实验证明了方法的有效性”，未给任何指标、
  基线对比数值、数据集名称；代码/数据未提供。方法细节（如谱特征的具
  体构造、代价权重）未核实。

### ★5 Spurious Information in Large Markets（经济 + 数学桥梁）
James Rice（单作者）；arXiv:2611.30998；2026-11-23。

- **研究问题与逻辑链：** 熵、KL 散度、互信息已是衡量一组金融变量揭示
  另一组多少信息的标准货币；在大截面里它们几乎总是由样本协方差矩阵
  算出，而该矩阵的噪音正是随机矩阵理论的研究对象。本文发展高斯信息
  泛函的随机矩阵理论并应用于市场。
- **方法深讲与结果：** 证明：用 n 个观测估计的 p 维与 r 维两组变量间
  的 plug-in 互信息，其期望超额（"spurious information"，虚假信息）
  有一个与真实依赖无关的 digamma 望远镜形式的精确表达式；独立情形下
  其分布是 Beta 变量之积；成比例增长情形下它随规模线性增长且方差为
  O(1)；同一量是 Jacobi 系综的线性谱统计量，由此得到 Wachter 定律对
  数矩的闭式；加入无信息坐标时虚假信息严格递增；在 CARA-高斯经济里，
  信号的确定性等价价值等于互信息除以风险厌恶系数，因此上述结果一一
  对应为“虚假信息价值”；典型相关相变定义了最小可检测信息的前沿。
  实证：1990–2026 年 49 个美国行业组合的日收益，记录了市场模态、BBP
  相变蕴含的行业特征向量可靠性、噪音修饰（noise dressing）的样本外
  成本，以及碳密集型与金融行业之间经精确偏差修正并控制市场后仍存在
  的信息关联。
- **可借鉴点：** 把“估计量偏差”写成精确闭式而非渐近阶的思路；信息论量
  与经济价值（CARA 下 MI/风险厌恶）的一一对应；用相变前沿界定“最小
  可检测信息”。
- **局限：** 高斯假设；实证部分的数值细节（偏差修正量、样本外成本大小）
  摘要未给；代码/数据未提供。理论部分的推导细节未核实（未读全文）。

其余 9 篇精简版深讲略：每篇的研究问题、方法要点与局限均以拉取摘要
为准，摘要未给的细节一律写“未核实”，不编链接、不编代码/数据链接。

## 4. Feed Health（本次用到的经济 / 数学源）

RSS 走 `check_feed`，API 走 adapter `health_check`：

| 源 | 结果 |
|---|---|
| arXiv API | ok（200；6 次调用 0 断连） |
| OpenAlex | error 429 |
| Semantic Scholar | error 429 |
| NBER RSS（跳转后） | ok（20 项；无日期） |
| arXiv RSS econ.EM / math.OC | empty（HTTP 200，0 项） |
| RePEc 猜测地址 | 404（地址本身可能不存在） |
| AMS 期刊 RSS | 403 |
| Oxford QJE / AEA AER 猜测地址 | 403 / 404 |

## 5. 本次修的通用代码问题（1 项，已推 GitHub）

**arXiv `id_list` 拉取失效（`Backend/adapters/arxiv/arxiv_adapter.py`）：**
`fetch("id_list:2611.xxxxx")` 会把 `id_list:…` 当作 `search_query` 发出去，
arXiv API 静默返回 0 条。本轮为前 3 篇深讲拉取完整摘要时实测复现。
已修为：`source_id` 以 `id_list:` 开头时改发 `id_list` 参数（不再发
`search_query`）；其余查询行为不变。回归测试 1 个
（`Backend/tests/test_arxiv_retry.py::test_id_list_fetch_uses_id_list_param`，
断言 URL 含 `id_list=…` 且不含 `search_query`）。实测验证：修复后
`id_list:2611.34057` 返回该论文，摘要 1174 字符。

**测试：** 全量 **85 通过、0 失败**（Backend 58 + EmailWorker 27；原来
84 个，新增 1 个回归测试）。本机需
`PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest`。

## 6. 仍未解决的问题（诚实清单）

- OpenAlex / Semantic Scholar 匿名调用在本机共享 IP 下 429（需 mailto /
  API Key 或换出口网络，均为可选增强）。
- arXiv RSS 空（第三轮连续复现）；经济 / 数学免费期刊 RSS 基本不可用
  （RePEc/AMS/QJE/AEA 猜测地址 404/403，NBER 是唯一可用的经济学 RSS，
  且无日期、无 DOI）。
- 关键词过滤对经济 / 数学召回不足（§2 漏网清单），且来源层面已确定
  主题的拉取不应再用同一套严格词过滤。
- **分类器缺口（最大发现，已于同日机制层修完，见 §9）：5 个硬编码簇
  对经济 / 数学基本不覆盖，72/92 无簇，命中多为子串误判。** 通用产品
  需要用户自定义簇或按来源学科标签分类，而不是靠这 5 个簇。
- NBER 条目无日期、无 DOI，在按新近 + DOI 的排序里系统性吃亏；标题
  含作者后缀（" -- by …"），解析未剥离。
- iOS 未编译、未真机验证；后端持续更新 + 推送未验证（docker 未跑、
  APNs 占位）——与此前状态相同。
- 摘要截断于 1500 字符（前 3 篇除外，用完整摘要核实）：深讲中凡摘要
  未给的方法细节、数据规模、代码/数据链接均写“未核实/未提供”，未编
  任何链接。

## 7. 通用性结论

**流程层面：通。** 同一套订阅（arXiv API 查询/分类 + RSS）→ 去重
（DOI/arXiv ID 精确匹配，本轮 13 条全部由此去重）→ 主题过滤（通用
函数，调用方传词）→ 排序 → 12 篇日报，在完全不相关的经济 + 数学上
无需改任何学科默认值就跑通了，原始池 120 条、去重 107 条、过滤后
92 条、日报名单经济 6 + 数学 6。arXiv API 的重试逻辑本轮未触发但
已在位；去重“不同 DOI 永不合并”的规则本轮未触发误合并。

**不通 / 有缺口的层面（同样是结论的一部分）：**

1. **分类不通（已于同日机制层修完，见 §8）。** 5 个硬编码簇换学科
   即失效（78% 无簇 + 子串误判）。这是三轮验证里第一次暴露的
   架构级缺口：分类已改成用户自定义簇（数据）+ 来源学科标签
   （数据文件）+ 词边界/最长短语/Uncategorized 回退，不再有硬
   编码簇。
2. **来源覆盖不通。** 经济 / 数学没有生物医学那样丰富的免费期刊
   RSS，基本只剩 arXiv + NBER；OpenAlex / Semantic Scholar 在本机
   共享 IP 下 429。换学科时“免费源丰富度”本身就是变量，不能假设
   每个学科都有 Nature / Science 级别的 RSS。
3. **关键词过滤召回不通。** 经济 / 数学的标题短、术语缩写多，标题/
   摘要词过滤会漏掉真相关论文（§2 清单）；来源层面已确定主题的拉取
   不应再过同一道严过滤。
4. **排序对无日期源不友好。** NBER 无日期、无 DOI，在现有评分里吃亏。

总评：**订阅—去重—日报这条主链路是通用的；分类、来源覆盖、过滤
召回、排序这四处是学科相关的，需要按学科调参或改产品决策。**
三轮切口（EEG/BCI → AI for Science → 经济/数学）合起来，通用性
的证据是：主链路三轮都跑通了；缺口也三轮递进地暴露出来了（第一轮
暴露 arXiv RSS 空与 API 断连，第二轮暴露去重误合并与 Crossref 查询
质量，第三轮暴露分类与过滤召回）。

## 8. 分类缺口修复（2026-11-30，机制层——不是再加几个簇）

**问题能不能一次性修好、以后换学科也不出问题？答案：机制能一次
性修好，覆盖率不能——两者要分开说。**

修在机制层（`Backend/intelligence/classification.py` 重写，
`Backend/intelligence/discipline_map.json` 与
`example_clusters.json` 为数据文件）：

1. **删掉写死簇。** 5 个硬编码簇（neuroscience、
   artificial_intelligence、signal_methods、clinical、hardware）及
   其关键词表已全部删除；出厂默认簇列表为空。
2. **三层机制，按优先级。** (a) 用户自定义簇（数据）：簇名 +
   关键词列表由调用方传入，或由 `ResearchInterest` 行按 `cluster`
   字段分组得到，存在数据库里，不在代码里；(b) 来源学科标签
   （数据）：arXiv 分类等来源元数据在 `discipline_map.json` 里查
   表映射（如 `econ.EM` → economics、`cs.AI` →
   computer_science），查不到返回空，绝不猜；(c) 词边界匹配 +
   最长短语优先 + Uncategorized 回退：关键词只按完整短语匹配，
   长短语重叠时长的赢（"neural network" 不再被 "neural" 抢走），
   末词允许规则复数（"neural network" 匹配 "neural networks"），
   什么都命中不了就归 Uncategorized，不硬塞进错簇。
3. **旧簇只作示例。** 原 5 个簇里只有 neuroscience /
   artificial_intelligence 以示例形式留在
   `example_clusters.json`（并补了 economics / mathematics 示例），
   且关键词已去掉裸通用词（"neural"、"brain"、"cognitive"、
   "sensor" 全部删除）；`classify()` 不传簇时永远不用它们。

**以后换学科要做什么 / 不要做什么：** 要做——加数据行：往
`example_clusters.json` 同类文件、用户自定义簇或
`discipline_map.json` 里加一行（簇名 + 关键词，或分类前缀 →
学科标签），或在 App 里新建一个簇；不要做——改代码、加测试里的
学科名、再硬编码一个簇。`test_classification_mechanism.py` 里有
一个虚构学科（marine archaeology）的测试专门证明这一点：只加
数据、不改代码就能分类正确。

**三轮复测（真实池，脚本在 /tmp，未进库）：** 用 EEG/BCI（78
条）、AI for Science（64 条）、经济/数学（日报 12 条）三轮验证
池的真实标题/摘要跑同一套新代码（簇由示例数据提供），与旧逻辑
逐条对比：
- EEG/BCI：新 neuroscience 72、Uncategorized 6（旧 78 全标
  neuroscience，含 6 条实际无 EEG 关键词的）；"neural network"
  出现时新分类的 neuroscience 命中经 `matched` 核查全部由
  eeg / electroencephalography / brain-computer interface /
  motor imagery 驱动，裸词 "neural" 在新代码里已不存在，不可
  能再造成该误判。
- AI for Science：新 artificial_intelligence 37、Uncategorized
  26（旧：neuroscience 19 含误判、Uncategorized 折合 18）；新
  26 条 Uncategorized 是诚实的——示例簇只覆盖 4 个方向，材料、
  生物、地球观测等没有用户定义的簇，就不该硬猜。
- 经济/数学日报 12 篇：新 economics 4、mathematics 7、
  artificial_intelligence 2，Uncategorized 0（旧：10 篇无簇，
  2 篇误判 neuroscience）。
- 全量测试 98 通过、0 失败（原来 85 个，新增 13 个机制测试，
  含虚构学科、子串/最长短语、词边界、复数、来源学科、未命中
  回退、三轮合成复测）。

**诚实局限（修完仍在，不是 bug）：** (a) 覆盖率取决于用户定义
的簇和来源的学科标签——示例簇很窄，不代表真实覆盖率；用户不
定义簇、来源又无学科标签时，论文就是 Uncategorized，这是设计
如此，不是漏标；(b) 复数规则只覆盖规则复数（-s），不规则复数
（matrix → matrices）仍会漏；(c) 来源层面已确定主题的拉取（如
NBER）仍建议不要再过严格标题/摘要词过滤（见 §2），分类修好不
等于过滤召回修好。

## 9. 交付物

- 本报告：`Documentation/validation-econ-math.md`
- 私人工作细节：`~/workspace/scholarfeed-validation-private/econ-math/`
  （`pull.py`、`pull_results.json`、`build_digest.py`、`digest_pool.json`、
  `health.json`、`notes.md`、`full_abstracts.json`）— 不进 git、不推 GitHub
- GitHub：https://github.com/abwoo/ScholarFeed（本轮 commit 见下，见
  交付汇总）
