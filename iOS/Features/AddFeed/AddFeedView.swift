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
                    Button("识别") { detection = FeedDetection.detect(input) }
                        .buttonStyle(.borderedProminent)
                        .disabled(input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                if let detection {
                    Section("识别结果") {
                        detectionRow(detection)
                    }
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
                Button("添加订阅") {
                    // Stable id from the feed URL (same uuid5 as the
                    // backend), so adding the same feed twice dedups
                    // instead of creating a second subscription.
                    addSubscription(Subscription(id: Subscription.uuid(forFeedURL: url), title: url.host ?? url.absoluteString, feedURL: url, sourceType: .rss))
                    dismiss()
                }
                .buttonStyle(.borderedProminent)
            }
        case .doi(let doi):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为 DOI 追踪").font(.headline)
                Text(doi).font(.caption).foregroundStyle(.secondary)
                Text("将通过 Crossref / 后端追踪该 DOI 的引用与版本，不直接拉取全文。")
                    .font(.caption).foregroundStyle(.secondary)
                Button("添加 DOI 追踪") {
                    addSubscription(Subscription(title: "DOI: \(doi)", sourceType: .crossref, feedStatus: .awaitingEmail))
                    dismiss()
                }
                .buttonStyle(.borderedProminent)
            }
        case .journal(let name):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为期刊：\(name)").font(.headline)
                Text("将订阅该期刊的 TOC / RSS（以期刊官网提供的订阅源为准）。")
                    .font(.caption).foregroundStyle(.secondary)
                Button("添加期刊订阅") {
                    addSubscription(Subscription(title: name, sourceType: .toc))
                    dismiss()
                }
                .buttonStyle(.borderedProminent)
            }
        case .keyword(let keyword, let cluster):
            VStack(alignment: .leading, spacing: 6) {
                Text("识别为关键词订阅：\(keyword)").font(.headline)
                if let cluster { Text("所属簇：\(cluster)").font(.caption).foregroundStyle(.secondary) }
                Text("由后端按关键词检索 Crossref / PubMed / arXiv，每天随日报推送。")
                    .font(.caption).foregroundStyle(.secondary)
                Button("添加关键词订阅") {
                    addSubscription(Subscription(title: "关键词：\(keyword)", sourceType: .rss, feedStatus: .awaitingEmail))
                    dismiss()
                }
                .buttonStyle(.borderedProminent)
            }
        case .unknown:
            Text("未能识别。请输入完整的 RSS/Atom/JSON Feed 地址、DOI（如 10.xxxx/…）、期刊名或关键词。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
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
