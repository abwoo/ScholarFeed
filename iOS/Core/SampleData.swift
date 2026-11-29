import Foundation

/// Labelled sample data, shown ONLY until the first real refresh.
/// Every paper here is an illustrative placeholder: real journal names,
/// but the titles are generic topic examples, and `doi` is always nil —
/// no DOI is ever invented. TodayView always shows the banner
/// "示例数据，非实时检索结果" while this data is on screen.
enum SampleData {

    /// Demo collections only, shown until the user adds their own.
    /// The app ships empty by default: no subscriptions are pre-installed.
    static let collections: [Collection] = [
        Collection(name: "核心顶刊", sortOrder: 0),
        Collection(name: "生命科学", sortOrder: 1),
        Collection(name: "医学与临床", sortOrder: 2),
        Collection(name: "人工智能", sortOrder: 3),
        Collection(name: "信号与方法", sortOrder: 4),
        Collection(name: "预印本", sortOrder: 5),
    ]

    /// Demo subscriptions: a few well-known public feeds, shipped as
    /// examples only. Keyword subscriptions have no feed URL: they are
    /// served by the backend, not by RSS.
    static var subscriptions: [Subscription] {
        let core = collections[0].id
        let lifeSci = collections[1].id
        let preprints = collections[5].id
        return [
            Subscription(title: "Nature", feedURL: URL(string: "https://www.nature.com/nature.rss"), sourceType: .rss, collectionID: core, unreadCount: 5),
            Subscription(title: "Science", feedURL: URL(string: "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=science"), sourceType: .rss, collectionID: core, unreadCount: 3),
            Subscription(title: "PNAS", feedURL: URL(string: "https://www.pnas.org/action/showFeed?jc=pnas&type=etoc&feed=rss"), sourceType: .rss, collectionID: core, unreadCount: 4),
            Subscription(title: "Science Advances", feedURL: URL(string: "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=sciadv"), sourceType: .rss, collectionID: core, unreadCount: 1),
            Subscription(title: "eLife", feedURL: URL(string: "https://observer.elifesciences.org/report/latest-articles"), sourceType: .rss, collectionID: core, unreadCount: 2),
            Subscription(title: "Nature Medicine", feedURL: URL(string: "https://www.nature.com/nm.rss"), sourceType: .rss, collectionID: lifeSci, unreadCount: 1),
            Subscription(title: "Nature Machine Intelligence", feedURL: URL(string: "https://www.nature.com/natmachintell.rss"), sourceType: .rss, collectionID: lifeSci, unreadCount: 0),
            Subscription(title: "arXiv cs.AI", feedURL: URL(string: "https://export.arxiv.org/api/query?search_query=cat:cs.AI"), sourceType: .arxiv, collectionID: preprints, unreadCount: 6),
            Subscription(title: "关键词：deep learning", sourceType: .rss, collectionID: lifeSci, feedStatus: .awaitingEmail, unreadCount: 0),
            Subscription(title: "Google Scholar 追踪：foundation models", sourceType: .googleScholar, collectionID: preprints, feedStatus: .awaitingEmail, unreadCount: 0),
        ]
    }

    /// 10 illustrative papers across disciplines. Titles are topic examples,
    /// not real papers. `doi`, `pmid` and `arxivId` are all nil on purpose.
    /// The two EEG/BCI papers are the validation-vertical examples
    /// (see README §验证路线); the rest show the UI is field-agnostic.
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
            paper("Agentic systems for autonomous scientific discovery (示例标题）", journal: "Nature Machine Intelligence", keywords: ["agentic AI", "AI Scientist"], daysAgo: 1, sourceType: .rss),
            paper("CRISPR-based point-of-care diagnostics: a methods review (示例标题）", journal: "Nature Biomedical Engineering", keywords: ["CRISPR", "diagnostics", "point-of-care"], daysAgo: 1, sourceType: .rss),
            paper("Ocean carbon uptake under warming scenarios: model comparison (示例标题）", journal: "Nature Climate Change", keywords: ["ocean carbon", "climate models"], daysAgo: 2, sourceType: .rss),
            paper("Quantum error correction with superconducting qubits: a progress review (示例标题）", journal: "Nature Reviews Physics", keywords: ["quantum error correction", "superconducting qubits"], daysAgo: 2, sourceType: .rss),
            paper("Wearable sensors for continuous glucose monitoring: validation study (示例标题）", journal: "Science Advances", keywords: ["wearable sensors", "glucose monitoring"], daysAgo: 2, sourceType: .rss),
            paper("Benchmarking protein structure prediction across model families (示例标题）", journal: "Nature Methods", keywords: ["protein structure prediction", "benchmarking"], daysAgo: 3, sourceType: .rss),
            paper("Causal inference from observational health records: methods and pitfalls (示例标题）", journal: "Nature Medicine", keywords: ["causal inference", "health records"], daysAgo: 3, sourceType: .rss),
            paper("Foundation models for weather forecasting (示例标题）", journal: "Nature Communications", keywords: ["foundation models", "weather forecasting"], daysAgo: 3, sourceType: .rss),
        ]
    }

    /// Demo keyword clusters (generic examples only). Users define their
    /// own clusters in the app; nothing here is a pre-installed subscription.
    static let keywordClusters: [KeywordCluster] = [
        KeywordCluster(id: 1, name: "Life Sciences", keywords: ["neural decoding", "cognitive neuroscience", "brain imaging", "attention", "memory"]),
        KeywordCluster(id: 2, name: "Artificial Intelligence", keywords: ["foundation models", "machine learning", "agentic AI", "autonomous research", "neural networks"]),
        KeywordCluster(id: 3, name: "Methods", keywords: ["signal processing", "source localization", "transfer learning", "open data", "reproducibility"]),
    ]
}
