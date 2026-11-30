import SwiftUI
import SwiftData

/// Add Feed: one smart input. Type a URL, DOI, journal name or keyword and
/// the app tells you what it recognised before subscribing anything.
///
/// Detection order: feed URL (RSS/Atom/JSON Feed) → DOI → journal name
/// (matched against the known-journal list) → keyword (matched against the
/// user's keyword clusters) → unknown, with a manual choice.
///
/// Third-party accounts (Google Scholar alerts, Scopus): the app NEVER
/// pretends those are subscribed. It only shows a configuration wizard
/// with the official entry point and explains that the alert arrives by
/// email; no ScholarFeed login, no stored third-party password.
struct AddFeedView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var input = ""
    @State private var detection: FeedDetection?
    @State private var isShowingThirdPartyAlert = false
    @State private var thirdPartyService: ThirdPartyService?
    /// Category for a newly added subscription. Default: ungrouped.
    @State private var selectedCollectionID: UUID? = nil
    /// Feed verification in progress (AddFeed fetches the URL once
    /// before creating anything) and its failure reason, if any.
    @State private var isVerifying = false
    @State private var addError: String?

    /// Prefilled from the Share Extension handoff (AppState.pendingSharedURL)
    /// or empty for a manual open. Copied into `input` on appear, then the
    /// pending value is cleared so the next open starts empty.
    var initialInput: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("智能识别") {
                    TextField("URL / DOI / 期刊名 / 关键词", text: $input, axis: .vertical)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("识别") {
                        detection = FeedDetection.detect(input)
                        addError = nil
                    }
                        .buttonStyle(.borderedProminent)
                        .disabled(input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                if let detection {
                    Section("识别结果") {
                        detectionRow(detection)
                    }
                }
                Section("分类") {
                    Picker("分类", selection: $selectedCollectionID) {
                        Text("未分组").tag(UUID?.none)
                        ForEach(appState.collections) { collection in
                            Text(collection.name).tag(UUID?.some(collection.id))
                        }
                    }
                    .pickerStyle(.menu)
                    Text("新建的订阅会放进所选分类；默认未分组，之后可在订阅详情页里移动。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Section("需要第三方账户的来源") {
                    ForEach(ThirdPartyService.allCases, id: \.self) { service in
                        Button(service.displayName) {
                            thirdPartyService = service
                            isShowingThirdPartyAlert = true
                        }
                    }
                    Text("Google Scholar 与 Scopus 提醒需在官方页面登录后开启邮件提醒；ScholarFeed 不代登、不保存你的账号密码，未配置前不会显示为“已订阅”。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Add Feed")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                // Share Extension handoff: prefill the shared URL/DOI and
                // run detection immediately, so the user only has to tap
                // "添加订阅". Clears the pending value afterwards.
                if input.isEmpty, !initialInput.isEmpty {
                    input = initialInput
                    detection = FeedDetection.detect(input)
                }
                appState.clearPendingSharedURL()
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("取消") { dismiss() }
                }
            }
            .alert(
                thirdPartyService?.displayName ?? "第三方账户",
                isPresented: $isShowingThirdPartyAlert,
                presenting: thirdPartyService
            ) { service in
                Button("打开官方入口") {
                    if let url = service.officialURL { openURL(url) }
                }
                Button("取消", role: .cancel) {}
            } message: { service in
                Text(service.wizardText)
            }
        }
    }

    /// Add a subscription and persist it: appending to AppState alone
    /// loses the subscription on the next launch (Store is the source
    /// of truth on restart). Upsert dedups on the stable id. Then pull
    /// once, so the new feed's papers reach Today without waiting for
    /// the user to happen to pull-to-refresh there.
    private func addSubscription(_ subscription: Subscription) {
        guard !appState.subscriptions.contains(where: { $0.id == subscription.id }) else { return }
        appState.subscriptions.append(subscription)
        Store.upsertSubscriptions([subscription], in: modelContext)
        Task { await appState.refreshToday(force: true) }
    }

    @ViewBuilder
    private func detectionRow(_ detection: FeedDetection) -> some View {
        switch detection {
        case .feed(let url, let format):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为 \(format) 订阅源").font(.headline)
                Text(url.absoluteString).font(.caption).foregroundStyle(.secondary)
                Text("添加前会先拉一次验证；如果是网站首页，会自动查找其 RSS/Atom 地址，不会把首页本身当作订阅建起来。")
                    .font(.caption).foregroundStyle(.secondary)
                Button("添加订阅") {
                    Task { await verifyAndAddFeed(url: url, format: format) }
                }
                .buttonStyle(.borderedProminent)
                .disabled(isVerifying)
                if isVerifying {
                    ProgressView("正在验证订阅源…")
                }
                if let addError {
                    Text(addError)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        case .doi(let doi):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为 DOI 追踪").font(.headline)
                Text(doi).font(.caption).foregroundStyle(.secondary)
                // No feed URL can be built from a bare DOI, so no
                // subscription is created: a tracker with no RSS address
                // would be a dead subscription. The user adds the RSS
                // feed of the journal or preprint server instead.
                Text("DOI 本身没有 RSS 订阅源，暂无法建成订阅。请直接输入刊载该论文的期刊或预印本 RSS 地址添加。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        case .journal(let name):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为期刊：\(name)").font(.headline)
                // Same rule as DOI: without a feed URL, do not create a
                // dead subscription. The app has no journal→RSS map; the
                // user pastes the RSS address the journal publishes.
                Text("该期刊暂无可用的 RSS 地址，无法建成订阅。请直接输入期刊官网提供的 RSS/Atom 地址添加。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        case .keyword(let keyword, let cluster):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为关键词订阅：\(keyword)").font(.headline)
                if let cluster { Text("所属簇：\(cluster)").font(.caption).foregroundStyle(.secondary) }
                // Keyword alerts have no RSS address either: no dead
                // subscription is created. Point at real feeds instead.
                Text("关键词订阅暂无 RSS 订阅源，无法建成订阅。请直接添加相关期刊或预印本的 RSS 源，或在搜索页保存检索式。")
                    .font(.caption).foregroundStyle(.secondary)
            }
        case .unknown:
            Text("未能识别。请输入完整的 RSS/Atom/JSON Feed 地址、DOI（如 10.xxxx/…）、期刊名或关键词。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    /// Verifies a feed URL before creating anything. The URL itself is
    /// tried first; when it is not a feed (typically a website homepage)
    /// feed discovery runs — the site's advertised `<link
    /// rel="alternate">` feeds, then the conventional paths. The first
    /// address that actually returns feed content becomes the
    /// subscription; the homepage itself never does. A URL that fails
    /// every attempt produces an explicit error and no subscription.
    private func verifyAndAddFeed(url: URL, format: String) async {
        addError = nil
        isVerifying = true
        defer { isVerifying = false }
        let client = RSSClient()
        let probe = Subscription(title: url.host ?? url.absoluteString, feedURL: url, sourceType: .rss)
        let direct = await client.fetchFeed(probe)
        if direct.status == .active || direct.status == .redirected {
            finishAddFeed(url: url, format: format, websiteURL: nil)
            return
        }
        if let found = await FeedDiscovery.discoverFeed(from: url, client: client) {
            finishAddFeed(url: found, format: FeedDiscovery.formatLabel(for: found), websiteURL: url)
            return
        }
        addError = "该地址拉不到订阅内容，也未找到该网站的 RSS/Atom 地址（已尝试页面声明与 /feed、/rss、/rss.xml、/atom.xml）。请直接输入 RSS/Atom 订阅地址。"
    }

    private func finishAddFeed(url: URL, format: String, websiteURL: URL?) {
        let id = Subscription.uuid(forFeedURL: url)
        if appState.subscriptions.contains(where: { $0.id == id }) {
            addError = "该订阅已存在，无需重复添加。"
            return
        }
        let sourceType: SourceType
        switch format {
        case "Atom": sourceType = .atom
        case "JSON Feed": sourceType = .jsonFeed
        default: sourceType = .rss
        }
        // Stable id from the feed URL (same uuid5 as the backend), so
        // adding the same feed twice dedups instead of creating a
        // second subscription.
        addSubscription(Subscription(id: id, title: url.host ?? url.absoluteString, feedURL: url, websiteURL: websiteURL, sourceType: sourceType, collectionID: selectedCollectionID))
        dismiss()
    }
}

// MARK: - Detection (pure logic)

enum FeedDetection: Equatable, Sendable {
    case feed(URL, String)          // url, format label ("RSS"/"Atom"/"JSON Feed")
    case doi(String)
    case journal(String)
    case keyword(String, String?)   // keyword, cluster name if known
    case unknown

    /// Well-known journal names the app can recognise offline.
    /// This is only the offline recognition set; the user's own
    /// journal list is synced by the backend.
    static let knownJournals: [String] = [
        "Nature", "Science", "Cell", "Neuron", "Nature Neuroscience",
        "Nature Biomedical Engineering", "Nature Machine Intelligence",
        "Nature Communications", "Science Advances", "Science Robotics",
        "PNAS", "eLife", "Current Biology", "Brain", "Nature Medicine",
        "Nature Methods", "Nature Reviews Neuroscience",
        "Trends in Cognitive Sciences", "Journal of Neural Engineering",
        "IEEE Transactions on Biomedical Engineering",
        "IEEE Transactions on Neural Systems and Rehabilitation Engineering",
        "NeuroImage", "Clinical Neurophysiology", "Brain Topography",
        "Journal of Neuroscience", "Journal of Cognitive Neuroscience",
        "Journal of Neurophysiology", "Brain Stimulation",
    ]

    static func detect(_ rawInput: String) -> FeedDetection {
        let input = rawInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !input.isEmpty else { return .unknown }

        // 1. URL?
        if let url = URL(string: input), url.scheme == "http" || url.scheme == "https" {
            let lower = input.lowercased()
            if lower.contains("doi.org/10.") || lower.hasPrefix("https://doi.org/") {
                return .doi(String(input.split(separator: "doi.org/").last ?? Substring(input)))
            }
            let format: String
            if lower.hasSuffix(".json") || lower.contains("json") { format = "JSON Feed" }
            else if lower.contains("atom") { format = "Atom" }
            else { format = "RSS" }
            return .feed(url, format)
        }
        // 2. Bare DOI, e.g. 10.1038/s41593-…
        if input.hasPrefix("10."), input.contains("/") {
            return .doi(input)
        }
        // 3. Journal name (case-insensitive).
        if let journal = knownJournals.first(where: { $0.lowercased() == input.lowercased() }) {
            return .journal(journal)
        }
        // 4. Keyword: any other text of 2+ characters is a new keyword
        // subscription. There are no preset clusters to match against;
        // the user's own saved searches live in SearchView.
        if input.count >= 2 {
            return .keyword(input, nil)
        }
        return .unknown
    }
}

enum ThirdPartyService: String, CaseIterable, Sendable {
    case googleScholar = "Google Scholar 提醒"
    case scopus = "Scopus 提醒"

    var displayName: String { rawValue }

    var officialURL: URL? {
        switch self {
        case .googleScholar: return URL(string: "https://scholar.google.com/")
        case .scopus: return URL(string: "https://www.scopus.com/")
        }
    }

    /// Configuration wizard copy: what the user must do on the official site.
    var wizardText: String {
        switch self {
        case .googleScholar:
            return "在 scholar.google.com 登录你的 Google 账号，创建学术提醒（作者/关键词），选择邮件接收。提醒到达邮箱后，ScholarFeed 的邮件接入（另行配置）会将其转为订阅内容。在此之前，它不会显示为已订阅。"
        case .scopus:
            return "在 scopus.com 登录机构账号，保存检索式并开启邮件/ RSS 提醒。提醒到达后由邮件接入转为订阅内容。在此之前，它不会显示为已订阅。"
        }
    }
}

// MARK: - Website → feed discovery (pure logic, no new UI)
//
// A homepage URL is not a feed. Discovery tries, in order:
// 1. the feeds the page itself advertises via
//    `<link rel="alternate" type="application/rss+xml|atom+xml">`;
// 2. the conventional paths /feed, /rss, /rss.xml, /atom.xml on the
//    same origin.
// Each candidate is verified with a real fetch (RSSClient): the first
// address that returns feed content wins. Only the feed the site
// publicly serves is read — no paywall bypass, no scraping of article
// pages. Returns nil when nothing validates.
enum FeedDiscovery {
    static let conventionalPaths = ["/feed", "/rss", "/rss.xml", "/atom.xml"]

    static func discoverFeed(from websiteURL: URL, client: RSSClient) async -> URL? {
        if let html = await fetchHTML(websiteURL) {
            for candidate in alternateLinks(in: html, baseURL: websiteURL) {
                guard candidate != websiteURL else { continue }
                if await isFeed(candidate, client: client) { return candidate }
            }
        }
        guard let origin = origin(of: websiteURL) else { return nil }
        for path in conventionalPaths {
            guard let candidate = URL(string: path, relativeTo: origin)?.absoluteURL else { continue }
            if await isFeed(candidate, client: client) { return candidate }
        }
        return nil
    }

    /// Same format heuristic as `FeedDetection.detect(_:)` so the
    /// discovered feed gets the right source type.
    static func formatLabel(for url: URL) -> String {
        let lower = url.absoluteString.lowercased()
        if lower.hasSuffix(".json") || lower.contains("json") { return "JSON Feed" }
        if lower.contains("atom") { return "Atom" }
        return "RSS"
    }

    private static func isFeed(_ url: URL, client: RSSClient) async -> Bool {
        let probe = Subscription(title: url.host ?? url.absoluteString, feedURL: url, sourceType: .rss)
        let result = await client.fetchFeed(probe)
        // A healthy feed that happens to return zero items still counts:
        // its status is .active/.redirected. Anything else (404, parse
        // failure, network failure) is not a feed.
        return result.status == .active || result.status == .redirected
    }

    private static func fetchHTML(_ url: URL) async -> String? {
        guard let (data, response) = try? await URLSession.shared.data(from: url),
              let http = response as? HTTPURLResponse,
              (200..<300).contains(http.statusCode) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private static func origin(of url: URL) -> URL? {
        guard var components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              components.scheme != nil, components.host != nil else { return nil }
        components.path = ""
        components.query = nil
        components.fragment = nil
        components.user = nil
        components.password = nil
        return components.url
    }

    /// `<link rel="alternate" type="application/rss+xml|atom+xml"
    /// href="…">` candidates, in document order, resolved against the
    /// page URL. Attribute order varies, so each `<link>` tag is checked
    /// as a whole instead of assuming `rel` comes before `type`.
    static func alternateLinks(in html: String, baseURL: URL) -> [URL] {
        guard let tagRegex = try? NSRegularExpression(pattern: "<link\\b[^>]*>", options: .caseInsensitive) else { return [] }
        let range = NSRange(html.startIndex..., in: html)
        var found: [URL] = []
        for match in tagRegex.matches(in: html, range: range) {
            guard let tagRange = Range(match.range, in: html) else { continue }
            let tag = String(html[tagRange])
            guard matches(pattern: "rel\\s*=\\s*[\"']alternate[\"']", in: tag),
                  matches(pattern: "type\\s*=\\s*[\"']application/(rss\\+xml|atom\\+xml)[\"']", in: tag),
                  let href = firstGroup(pattern: "href\\s*=\\s*[\"']([^\"']+)[\"']", in: tag),
                  let url = URL(string: href, relativeTo: baseURL)?.absoluteURL,
                  url.scheme == "http" || url.scheme == "https",
                  !found.contains(url) else { continue }
            found.append(url)
        }
        return found
    }

    private static func matches(pattern: String, in text: String) -> Bool {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive) else { return false }
        return regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
    }

    private static func firstGroup(pattern: String, in text: String) -> String? {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: .caseInsensitive),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              match.numberOfRanges > 1,
              let range = Range(match.range(at: 1), in: text) else { return nil }
        return String(text[range])
    }
}
