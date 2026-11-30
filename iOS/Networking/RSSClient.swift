import Foundation

/// Local feed client: pulls RSS 2.0, Atom and JSON Feed directly, on-device.
/// Used when no backend is configured, and as the offline fallback.
/// Respects feed rate limits: one fetch per feed at a time, and callers
/// should space refreshes (no parallel hammering of a single host;
/// RSS hosts get the same courtesy as API hosts).
///
/// This client never scrapes Google Scholar pages and never bypasses a
/// paywall: it only reads the feed XML/JSON the publisher itself serves.
actor RSSClient {
    private let session: URLSession
    private let parser = FeedParser()

    init(session: URLSession = .shared) {
        self.session = session
    }

    enum FeedError: Error, LocalizedError {
        case invalidURL
        case badStatus(Int)
        case unsupportedFormat
        case parseFailed(String)

        var errorDescription: String? {
            switch self {
            case .invalidURL: return "订阅地址无效，请检查订阅地址。"
            case .badStatus(let code):
                switch code {
                case 429: return "该订阅限流，请稍后再试。"
                case 401, 403: return "该订阅需要登录或权限，请检查订阅地址或登录状态。"
                case 500...599: return "服务器故障（HTTP \(code)），请稍后重试。"
                default: return "该订阅返回 HTTP \(code)，请稍后重试。"
                }
            case .unsupportedFormat: return "该订阅不是 RSS、Atom 或 JSON Feed 格式。"
            case .parseFailed(let detail): return "解析失败：\(detail)"
            }
        }

        /// User-facing reason in Chinese: `fetchFeed` returns this in its
        /// `error` slot so detail pages and Today can say *why* a feed
        /// came back empty instead of showing a silent blank list.
        /// Network failures are reported by the caller, not here.
        var chineseDescription: String {
            errorDescription ?? "解析失败，请稍后重试。"
        }
    }

    /// Fetches one feed and returns its papers (deduplicated, newest first).
    /// `status` reports the health outcome for FeedsView; `error` is the
    /// Chinese reason when nothing came back (nil URL, HTTP status, parse
    /// failure, network failure, or a healthy feed with zero items) and
    /// nil on a successful non-empty fetch, so callers never have to
    /// guess why a list is empty.
    func fetchFeed(_ subscription: Subscription) async -> (papers: [Paper], status: FeedStatus, error: String?) {
        guard let url = subscription.feedURL else {
            return ([], .awaitingEmail, "该订阅暂无 RSS 地址")
        }
        let data: Data
        let response: URLResponse
        do {
            // Per-feed timeout: the shared session's 60s default, times
            // one slow feed after another in a sequential refresh, could
            // leave Today spinning for minutes. 30s bounds one feed;
            // the failure is reported, never silent.
            var request = URLRequest(url: url)
            request.timeoutInterval = 30
            (data, response) = try await session.data(for: request)
        } catch let urlError as URLError
            where urlError.code == .appTransportSecurityRequiresSecureConnection {
            // ATS (NSAllowsArbitraryLoads=false) blocks cleartext http
            // feeds. Say so in Chinese instead of surfacing the English
            // system text as a generic "网络失败".
            return ([], .unknown, "该订阅使用不安全的 http 地址，已被系统拦截（App Transport Security），请改用 https 地址")
        } catch {
            return ([], .unknown, "网络失败：\(error.userFacingMessage)")
        }
        if let http = response as? HTTPURLResponse {
            if http.statusCode == 404 {
                return ([], .notFound, "该订阅返回 HTTP 404，订阅地址不存在或已失效")
            }
            if !(200..<300).contains(http.statusCode) {
                let reason: String
                switch http.statusCode {
                case 429: reason = "该订阅限流，请稍后再试"
                case 401, 403: reason = "该订阅需要登录或权限，请检查订阅地址或登录状态"
                case 500...599: reason = "服务器故障（HTTP \(http.statusCode)），请稍后重试"
                default: reason = "该订阅返回 HTTP \(http.statusCode)"
                }
                return ([], .unknown, reason)
            }
        }
        do {
            let papers = try parser.parse(data, sourceTitle: subscription.title, sourceType: subscription.sourceType)
            let status: FeedStatus = (response as? HTTPURLResponse)?.url != url ? .redirected : .active
            let sorted = Deduplication.deduplicate(papers)
                .sorted(by: { ($0.publishedAt ?? .distantPast) > ($1.publishedAt ?? .distantPast) })
            if sorted.isEmpty {
                return ([], status, "该订阅本次未返回任何论文")
            }
            return (sorted, status, nil)
        } catch let feedError as FeedError {
            return ([], .unknown, feedError.chineseDescription)
        } catch {
            return ([], .unknown, "解析失败：\(error.userFacingMessage)")
        }
    }
}

// MARK: - Feed parsing (RSS 2.0 / Atom / JSON Feed, Foundation only)

final class FeedParser: NSObject, XMLParserDelegate, @unchecked Sendable {
    private var papers: [Paper] = []
    private var currentItem: [String: String] = [:]
    private var currentElement = ""
    private var currentText = ""
    private var inItem = false
    private var sourceTitle = ""
    private var sourceType: SourceType = .rss
    private var parseError: Error?

    func parse(_ data: Data, sourceTitle: String, sourceType: SourceType) throws -> [Paper] {
        // JSON Feed first: it starts with "{".
        if let first = data.first, first == UInt8(ascii: "{") {
            return try parseJSONFeed(data, sourceTitle: sourceTitle, sourceType: sourceType)
        }
        self.sourceTitle = sourceTitle
        self.sourceType = sourceType
        self.papers = []
        self.parseError = nil
        let xml = XMLParser(data: data)
        xml.delegate = self
        guard xml.parse() else {
            throw RSSClient.FeedError.parseFailed(parseError?.userFacingMessage ?? "XML 解析失败，文件损坏或格式不正确")
        }
        if let error = parseError { throw error }
        return papers
    }

    private func parseJSONFeed(_ data: Data, sourceTitle: String, sourceType: SourceType) throws -> [Paper] {
        struct JSONFeed: Decodable {
            struct Item: Decodable {
                var id: String?
                var title: String?
                var content_text: String?
                var summary: String?
                var url: String?
                var external_url: String?
                var image: String?
                var date_published: String?
                var authors: [JSONAuthor]?
                struct JSONAuthor: Decodable { var name: String? }
            }
            var items: [Item]
        }
        let feed = try JSONDecoder().decode(JSONFeed.self, from: data)
        let formatter = ISO8601DateFormatter()
        return feed.items.compactMap { item in
            guard let rawTitle = item.title, !rawTitle.isEmpty else { return nil }
            // JSON Feed 的标题/摘要是本地解析路径，后端不覆盖：
            // 标题解一次 HTML 实体，摘要去标签并解实体。
            let title = rawTitle.htmlDecoded
            let authors = (item.authors ?? []).compactMap { $0.name }.map {
                Author(givenName: nil, familyName: $0, affiliation: nil, orcid: nil)
            }
            return Paper(
                id: item.id ?? "jsonfeed-\(Deduplication.normalisedTitle(title))",
                title: title,
                authors: authors,
                doi: nil, pmid: nil, arxivId: nil,
                journal: sourceTitle,
                publishedAt: item.date_published.flatMap(formatter.date(from:)),
                abstract: (item.summary ?? item.content_text)?.strippingHTML,
                keywords: [],
                source: sourceTitle,
                sourceType: sourceType,
                openAccess: false,
                pdfUrl: item.url.flatMap(SafeURL.url(from:)),
                imageURL: item.image.flatMap(Self.imageURL(from:)),
                versions: []
            )
        }
    }

    /// Accepts only http(s) image URLs: a feed that hands back a relative
    /// path, a data: URI or a non-image URL must not become a Paper image.
    static func imageURL(from string: String) -> URL? {
        guard let url = SafeURL.url(from: string),
              let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else { return nil }
        return url
    }

    /// True when the URL looks like an image: an explicit image MIME type,
    /// a medium="image" marker, or a known image extension. Used so an
    /// <enclosure> carrying a PDF or audio file is never mistaken for a
    /// cover image.
    static func looksLikeImage(urlString: String, mimeType: String?, medium: String?) -> Bool {
        if let mimeType, mimeType.lowercased().hasPrefix("image/") { return true }
        if medium?.lowercased() == "image" { return true }
        let path = urlString.lowercased().components(separatedBy: "?").first?.components(separatedBy: "#").first ?? urlString.lowercased()
        return ["jpg", "jpeg", "png", "gif", "webp", "avif"].contains { path.hasSuffix(".\($0)") }
    }

    // MARK: XMLParserDelegate (RSS <item> and Atom <entry>)

    func parser(_ parser: XMLParser, didStartElement elementName: String, namespaceURI: String?, qualifiedName qName: String?, attributes attributeDict: [String: String] = [:]) {
        if elementName == "item" || elementName == "entry" {
            inItem = true
            currentItem = [:]
            if elementName == "entry", let href = attributeDict["href"] {
                currentItem["link"] = href
            }
        }
        currentElement = elementName
        currentText = ""
        // An Atom image enclosure must not become the article link: only a
        // non-image <link> is the article/PDF URL (a PDF enclosure keeps
        // the old behaviour of landing in currentItem["link"]).
        if elementName == "link", inItem, let href = attributeDict["href"], !href.isEmpty {
            let isImageEnclosure = attributeDict["rel"] == "enclosure"
                && Self.looksLikeImage(urlString: href, mimeType: attributeDict["type"], medium: nil)
            if !isImageEnclosure {
                currentItem["link"] = href
            }
        }
        // Item image, RSS only (no image host is ever contacted beyond the
        // address the feed itself publishes): <enclosure type="image/…">,
        // <media:content medium="image"> and <media:thumbnail>. Kept in
        // three separate slots so makePaper can prefer media:content over
        // enclosure over thumbnail regardless of element order in the feed.
        // Atom image enclosures arrive as <link rel="enclosure"
        // type="image/…" href="…"/>; the plain article link above is
        // untouched by that branch.
        // NOTE: XMLParser runs with namespace processing OFF (the
        // default), so elementName carries the prefix ("media:content",
        // "dc:creator") and qName is nil. Both spellings are checked so
        // the branch also survives namespace processing being turned on.
        if inItem {
            if elementName == "enclosure", let url = attributeDict["url"],
               Self.looksLikeImage(urlString: url, mimeType: attributeDict["type"], medium: nil) {
                currentItem["imageEnclosure"] = url
            } else if qName == "media:content" || elementName == "media:content",
                      let url = attributeDict["url"],
                      Self.looksLikeImage(urlString: url, mimeType: attributeDict["type"], medium: attributeDict["medium"]) {
                currentItem["imageMediaContent"] = url
            } else if qName == "media:thumbnail" || elementName == "media:thumbnail",
                      let url = attributeDict["url"] {
                currentItem["imageThumbnail"] = url
            } else if elementName == "link", attributeDict["rel"] == "enclosure",
                      let href = attributeDict["href"],
                      Self.looksLikeImage(urlString: href, mimeType: attributeDict["type"], medium: nil) {
                currentItem["imageEnclosure"] = href
            }
        }
    }

    func parser(_ parser: XMLParser, foundCharacters string: String) {
        currentText += string
    }

    func parser(_ parser: XMLParser, didEndElement elementName: String, namespaceURI: String?, qualifiedName qName: String?) {
        guard inItem else { return }
        if elementName == "item" || elementName == "entry" {
            if let paper = makePaper(from: currentItem) { papers.append(paper) }
            inItem = false
            return
        }
        let value = currentText.trimmingCharacters(in: .whitespacesAndNewlines)
        if !value.isEmpty {
            switch elementName {
            case "title": currentItem["title"] = value
            case "link": if currentItem["link"] == nil { currentItem["link"] = value }
            case "description", "summary": currentItem["abstract"] = value
            case "pubDate", "published", "updated": currentItem["date"] = value
            case "guid", "id": currentItem["guid"] = value
            case "dc:creator", "author": currentItem["author"] = value
            default: break
            }
        }
    }

    func parser(_ parser: XMLParser, parseErrorOccurred parseError: Error) {
        self.parseError = parseError
    }

    private func makePaper(from item: [String: String]) -> Paper? {
        guard let rawTitle = item["title"], !rawTitle.isEmpty else { return nil }
        // XMLParser 已解标准实体；再解一次只处理双重编码的实体，
        // 正常标题不受影响。摘要常是 CDATA 包的 HTML：去标签并解实体，
        // 不把 <p> 标签原样显示。
        let title = rawTitle.htmlDecoded
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
        let date = item["date"].flatMap(formatter.date(from:)) ?? item["date"].flatMap(ISO8601DateFormatter().date(from:))
        let authors: [Author] = item["author"].map { [Author(givenName: nil, familyName: $0, affiliation: nil, orcid: nil)] } ?? []
        // Cover image priority: media:content > image enclosure > thumbnail.
        // Paper.imageURL is the optional field the persistence group adds
        // to Models.swift (and StoredPaper); nothing here invents an image
        // — nil when the feed published none.
        let imageURL = item["imageMediaContent"].flatMap(Self.imageURL(from:))
            ?? item["imageEnclosure"].flatMap(Self.imageURL(from:))
            ?? item["imageThumbnail"].flatMap(Self.imageURL(from:))
        return Paper(
            id: item["guid"] ?? "rss-\(Deduplication.normalisedTitle(title))",
            title: title,
            authors: authors,
            doi: nil, pmid: nil, arxivId: nil,
            journal: sourceTitle,
            publishedAt: date,
            abstract: item["abstract"]?.strippingHTML,
            keywords: [],
            source: sourceTitle,
            sourceType: sourceType,
            openAccess: false,
            pdfUrl: item["link"].flatMap(SafeURL.url(from:)),
            imageURL: imageURL,
            versions: []
        )
    }
}
