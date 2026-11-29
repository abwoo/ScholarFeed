import Foundation

/// Labelled sample data, shown ONLY until the first real refresh.
/// Every paper here is an illustrative placeholder: real journal names,
/// but the titles are generic topic examples, and `doi` is always nil —
/// no DOI is ever invented. TodayView always shows the banner
/// "示例数据，非实时检索结果" while this data is on screen.
enum SampleData {

    static let collections: [Collection] = [
        Collection(name: "01 核心顶刊", sortOrder: 0),
        Collection(name: "02 EEG与脑机接口核心", sortOrder: 1),
        Collection(name: "03 神经科学与认知临床", sortOrder: 2),
        Collection(name: "04 AI与智能体", sortOrder: 3),
        Collection(name: "05 信号硬件与方法", sortOrder: 4),
        Collection(name: "06 预印本与综合", sortOrder: 5),
    ]

    /// Subscriptions whose feed URLs are copied verbatim from the verified
    /// FeedFlow_Usable_v2.opml (367 feeds). Keyword subscriptions have no
    /// feed URL: they are served by the backend, not by RSS.
    static var subscriptions: [Subscription] {
        let core = collections[0].id
        let eeg = collections[1].id
        let preprints = collections[5].id
        return [
            Subscription(title: "Nature Neuroscience", feedURL: URL(string: "https://www.nature.com/neuro.rss"), sourceType: .rss, collectionID: core, unreadCount: 3),
            Subscription(title: "Nature", feedURL: URL(string: "https://www.nature.com/nature.rss"), sourceType: .rss, collectionID: core, unreadCount: 5),
            Subscription(title: "Neuron", feedURL: URL(string: "https://rss.sciencedirect.com/publication/science/08966273"), sourceType: .rss, collectionID: core, unreadCount: 2),
            Subscription(title: "PNAS", feedURL: URL(string: "https://www.pnas.org/action/showFeed?jc=pnas&type=etoc&feed=rss"), sourceType: .rss, collectionID: core, unreadCount: 4),
            Subscription(title: "Science Advances", feedURL: URL(string: "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=sciadv"), sourceType: .rss, collectionID: core, unreadCount: 1),
            Subscription(title: "eLife", feedURL: URL(string: "https://observer.elifesciences.org/report/latest-articles"), sourceType: .rss, collectionID: core, unreadCount: 2),
            Subscription(title: "Clinical Neurophysiology", feedURL: URL(string: "https://rss.sciencedirect.com/publication/science/13882457"), sourceType: .rss, collectionID: eeg, unreadCount: 1),
            Subscription(title: "Brain Topography", feedURL: URL(string: "https://link.springer.com/search.rss?facet-journal-id=10548"), sourceType: .rss, collectionID: eeg, unreadCount: 0),
            Subscription(title: "EEG Decoding (arXiv)", feedURL: URL(string: "https://export.arxiv.org/api/query?search_query=all:%22EEG%20Decoding%22"), sourceType: .arxiv, collectionID: preprints, unreadCount: 6),
            Subscription(title: "关键词：closed-loop BCI", sourceType: .rss, collectionID: eeg, feedStatus: .awaitingEmail, unreadCount: 0),
            Subscription(title: "Google Scholar 追踪：EEG foundation model", sourceType: .googleScholar, collectionID: preprints, feedStatus: .awaitingEmail, unreadCount: 0),
        ]
    }

    /// 10 illustrative papers. Titles are topic examples, not real papers.
    /// `doi`, `pmid` and `arxivId` are all nil on purpose.
    static var todayPapers: [Paper] {
        let day = Date()
        func paper(_ title: String, journal: String, keywords: [String], daysAgo: Int, sourceType: SourceType) -> Paper {
            Paper(
                id: "sample-\(Deduplication.normalisedTitle(title))",
                title: title,
                authors: [],
                doi: nil, pmid: nil, arxivId: nil,
                journal: journal,
                publishedAt: Calendar.current.date(byAdding: .day, value: -daysAgo, to: day),
                abstract: "示例摘要：这是一条示例数据，用于展示排版与字段，不是某篇真实论文的摘要。接入真实订阅源后，此处显示真实摘要。",
                keywords: keywords,
                source: journal,
                sourceType: sourceType,
                openAccess: false,
                pdfUrl: nil,
                versions: []
            )
        }
        return [
            paper("Closed-loop brain–computer interface decoding with cross-subject transfer (示例标题）", journal: "Nature Neuroscience", keywords: ["closed-loop BCI", "EEG decoding", "cross-subject"], daysAgo: 0, sourceType: .rss),
            paper("Motor imagery EEG decoding with a foundation model (示例标题）", journal: "Journal of Neural Engineering", keywords: ["motor imagery", "EEG foundation model"], daysAgo: 0, sourceType: .rss),
            paper("Sleep-stage classification from wearable EEG: methods and limits (示例标题）", journal: "Clinical Neurophysiology", keywords: ["sleep stage classification", "wearable EEG"], daysAgo: 1, sourceType: .rss),
            paper("Neural decoding benchmarks across subjects and sessions (示例标题）", journal: "Neuron", keywords: ["neural decoding", "cross-subject"], daysAgo: 1, sourceType: .rss),
            paper("Agentic systems for autonomous scientific discovery (示例标题）", journal: "Nature Machine Intelligence", keywords: ["agentic AI", "AI Scientist"], daysAgo: 1, sourceType: .rss),
            paper("Artifact removal for ambulatory EEG recordings (示例标题）", journal: "NeuroImage", keywords: ["artifact removal", "ambulatory EEG"], daysAgo: 2, sourceType: .rss),
            paper("Dry-electrode EEG for neurorehabilitation: a methods review (示例标题）", journal: "Frontiers in Human Neuroscience", keywords: ["dry electrode", "neurorehabilitation"], daysAgo: 2, sourceType: .rss),
            paper("Source localisation of epileptiform activity from scalp EEG (示例标题）", journal: "Brain Topography", keywords: ["source localization", "epilepsy"], daysAgo: 2, sourceType: .rss),
            paper("EEG microstates and attention: a replication note (示例标题）", journal: "Trends in Cognitive Sciences", keywords: ["EEG microstates", "attention"], daysAgo: 3, sourceType: .rss),
            paper("Quantum sensing with NV centres for neural signals (示例标题）", journal: "Nature Reviews Physics", keywords: ["quantum sensing", "NV center"], daysAgo: 3, sourceType: .rss),
        ]
    }

    /// The 8 keyword clusters from the literature-monitor plan (520 keywords).
    /// Only representative keywords are listed here; the full list lives in
    /// literature-subscriptions/keywords.txt and is synced by the backend.
    static let keywordClusters: [KeywordCluster] = [
        KeywordCluster(id: 1, name: "EEG / BCI 核心", keywords: ["EEG decoding", "closed-loop BCI", "motor imagery", "ERP", "microstates"]),
        KeywordCluster(id: 2, name: "Agentic AI for Science", keywords: ["agentic AI", "AI Scientist", "autonomous research agent", "hypothesis generation"]),
        KeywordCluster(id: 3, name: "脑模型 / 基础模型", keywords: ["EEG foundation model", "brain foundation model", "neural decoding", "digital twin"]),
        KeywordCluster(id: 4, name: "信号处理 / 解码方法", keywords: ["artifact removal", "source localization", "cross-subject generalization", "transfer learning"]),
        KeywordCluster(id: 5, name: "可穿戴 / 硬件", keywords: ["dry electrode", "ear-EEG", "wearable EEG", "flexible sensors", "analog front-end"]),
        KeywordCluster(id: 6, name: "临床 / 睡眠", keywords: ["epilepsy monitoring", "sleep stage classification", "cognitive decline", "neurorehabilitation"]),
        KeywordCluster(id: 7, name: "量子传感", keywords: ["NV center", "quantum sensing", "OPM-MEG", "quantum neuroscience"]),
        KeywordCluster(id: 8, name: "日本 / RIKEN", keywords: ["Japan", "Neuroscience", "BCI", "robotics"]),
    ]
}
