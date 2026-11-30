import Foundation

/// Minimal OPML 2.0 parser for the user's own OPML files.
///
/// Parses `<outline text="…" xmlUrl="…" htmlUrl="…" type="rss"/>` nested
/// under category outlines. Unknown attributes are ignored; a missing
/// `xmlUrl` on a leaf outline means "not a feed" and is skipped.
/// Throws `OPMLError` on malformed XML instead of returning partial data.
enum OPMLParser {

    enum OPMLError: Error, LocalizedError {
        case invalidXML(String)
        case noFeedsFound

        var errorDescription: String? {
            switch self {
            case .invalidXML(let detail): return "Invalid OPML: \(detail)"
            case .noFeedsFound: return "No feeds found in this OPML file."
            }
        }
    }

    struct ImportedFeed: Hashable, Sendable {
        var title: String
        var feedURL: URL
        var websiteURL: URL?
        var category: String?
        /// The OPML `type` attribute, preserved so export writes it back
        /// instead of always writing `type="rss"`. Defaults to `.rss`
        /// for files that omit it (the common case).
        var sourceType: SourceType = .rss
    }

    /// Everything an OPML document holds: feeds plus every category
    /// outline, in document order — including categories that contain no
    /// feed. A file with only empty categories has no feeds but still
    /// has groups worth importing; `parse(_:)` (below) keeps throwing
    /// `noFeedsFound` for those, this type does not.
    struct ParsedOPML: Sendable {
        var feeds: [ImportedFeed]
        var categories: [String]
    }

    /// Parses OPML data into feeds, preserving document order and grouping
    /// each feed under its nearest enclosing category outline.
    static func parse(_ data: Data) throws -> [ImportedFeed] {
        let document = try parseDocument(data)
        guard !document.feeds.isEmpty else { throw OPMLError.noFeedsFound }
        return document.feeds
    }

    /// Parses OPML data into feeds AND categories. Throws `invalidXML`
    /// on malformed XML and `noFeedsFound` only when the file holds
    /// neither feeds nor categories at all — a file of only empty
    /// categories parses fine, with `feeds` empty and `categories` set.
    static func parseDocument(_ data: Data) throws -> ParsedOPML {
        let parser = OPMLXMLParser(data: data)
        let (feeds, categories) = try parser.parseDocument()
        guard !feeds.isEmpty || !categories.isEmpty else { throw OPMLError.noFeedsFound }
        return ParsedOPML(feeds: feeds, categories: categories)
    }

    /// Converts parsed feeds into app subscriptions, one collection per
    /// OPML category. Callers persist the returned values.
    ///
    /// `categories` is every category outline in the file, including
    /// empty ones: those become Collections too, so importing a file
    /// with a feed-less group does not silently drop the group. Pass
    /// `parseDocument(_:).categories`; the default `[]` keeps the old
    /// behaviour (collections only for categories that hold a feed).
    ///
    /// Ids are stable, not random: a collection's id is uuid5 of its
    /// category name and a subscription's id is uuid5 of its feed URL
    /// (see Core/UUIDv5.swift — same derivation as the backend), so
    /// importing the same file twice yields the same ids twice and the
    /// store upsert turns the second import into a no-op. A feed URL
    /// that appears twice in one file (e.g. under two categories) is
    /// kept once, under its first category.
    static func subscriptions(from feeds: [ImportedFeed], categories: [String] = []) -> (collections: [Collection], subscriptions: [Subscription]) {
        var collections: [Collection] = []
        var collectionIDs: [String: UUID] = [:]
        var subscriptions: [Subscription] = []
        var seenSubscriptionIDs: Set<UUID> = []

        func collectionID(for category: String) -> UUID {
            if let existing = collectionIDs[category] { return existing }
            let collection = Collection(id: Collection.uuid(forName: category),
                                        name: category, sortOrder: collections.count)
            collectionIDs[category] = collection.id
            collections.append(collection)
            return collection.id
        }

        // Empty categories first, in document order: they get a
        // Collection even though no feed below will reference them.
        for category in categories {
            _ = collectionID(for: category)
        }

        for feed in feeds {
            let category = feed.category ?? "Uncategorised"
            let collectionID = collectionID(for: category)
            let subscriptionID = Subscription.uuid(forFeedURL: feed.feedURL)
            guard !seenSubscriptionIDs.contains(subscriptionID) else { continue }
            seenSubscriptionIDs.insert(subscriptionID)
            subscriptions.append(Subscription(
                id: subscriptionID,
                title: feed.title,
                feedURL: feed.feedURL,
                websiteURL: feed.websiteURL,
                sourceType: feed.sourceType,
                collectionID: collectionID
            ))
        }
        return (collections, subscriptions)
    }

    /// OPML `type` for a source type. RSS/Atom/JSON map to the standard
    /// values; anything else (Crossref, TOC, …) is written as its
    /// display name and read back by `sourceType(forOPMLType:)` below,
    /// so the round-trip preserves it instead of collapsing to "rss".
    static func opmlType(for sourceType: SourceType) -> String {
        switch sourceType {
        case .rss: return "rss"
        case .atom: return "atom"
        case .jsonFeed: return "json"
        default: return sourceType.rawValue
        }
    }

    /// The inverse of `opmlType(for:)`. Unknown or missing values fall
    /// back to `.rss`, the historical default.
    static func sourceType(forOPMLType raw: String?) -> SourceType {
        switch raw?.lowercased() {
        case "rss": return .rss
        case "atom": return .atom
        case "json", "jsonfeed", "json feed": return .jsonFeed
        case "crossref": return .crossref
        case "toc": return .toc
        case "pubmed": return .pubMed
        case "arxiv": return .arxiv
        case "europe pmc": return .europePMC
        case "preprint": return .preprint
        case "google scholar": return .googleScholar
        case "scopus": return .scopus
        default: return .rss
        }
    }

    /// Serialises subscriptions back to OPML 2.0 for export.
    static func export(collections: [Collection], subscriptions: [Subscription]) -> String {
        var lines: [String] = []
        lines.append("<?xml version=\"1.0\" encoding=\"UTF-8\"?>")
        lines.append("<opml version=\"2.0\">")
        lines.append("  <head><title>ScholarFeed subscriptions</title></head>")
        lines.append("  <body>")
        let sorted = collections.sorted { $0.sortOrder < $1.sortOrder }
        for collection in sorted {
            lines.append("    <outline text=\"\(escape(collection.name))\">")
            for sub in subscriptions.filter({ $0.collectionID == collection.id }) {
                if let line = exportOutline(for: sub, indent: "      ") {
                    lines.append(line)
                }
            }
            lines.append("    </outline>")
        }
        // Subscriptions without a collection.
        let ungrouped = subscriptions.filter { $0.collectionID == nil }
        for sub in ungrouped {
            if let line = exportOutline(for: sub, indent: "    ") {
                lines.append(line)
            }
        }
        lines.append("  </body>")
        lines.append("</opml>")
        return lines.joined(separator: "\n")
    }

    /// One `<outline …/>` line for a subscription, or nil when the
    /// subscription has no feed URL: tracker-only subscriptions (DOI /
    /// keyword, no RSS address) have no OPML feed form, and exporting
    /// them with an empty `xmlUrl` would re-import as a phantom
    /// category. `htmlUrl` is written only when a website URL exists.
    private static func exportOutline(for sub: Subscription, indent: String) -> String? {
        guard let url = sub.feedURL?.absoluteString else { return nil }
        var line = "\(indent)<outline text=\"\(escape(sub.title))\" type=\"\(opmlType(for: sub.sourceType))\" xmlUrl=\"\(escape(url))\""
        if let site = sub.websiteURL?.absoluteString {
            line += " htmlUrl=\"\(escape(site))\""
        }
        line += "/>"
        return line
    }

    private static func escape(_ string: String) -> String {
        string
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "\"", with: "&quot;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }
}

// MARK: - XMLParser delegate (private)

private final class OPMLXMLParser: NSObject, XMLParserDelegate {
    private let data: Data
    private var feeds: [OPMLParser.ImportedFeed] = []
    /// Every category outline, in document order, deduped — including
    /// categories with no feed inside, so import can keep empty groups.
    private var categories: [String] = []
    private var categoryStack: [String] = []
    /// Parallel stack: true when the matching `<outline>` opened a category
    /// (no xmlUrl), false when it was a feed leaf. End tags pop both stacks,
    /// so a feed's end tag never pops its enclosing category.
    private var outlineStack: [Bool] = []
    private var parseError: Error?

    init(data: Data) { self.data = data }

    func parseDocument() throws -> ([OPMLParser.ImportedFeed], [String]) {
        let parser = XMLParser(data: data)
        parser.delegate = self
        guard parser.parse() else {
            throw OPMLParser.OPMLError.invalidXML(parseError?.localizedDescription ?? parser.parserError?.localizedDescription ?? "unknown error")
        }
        if let error = parseError { throw error }
        return (feeds, categories)
    }

    func parser(_ parser: XMLParser, didStartElement elementName: String, namespaceURI: String?, qualifiedName qName: String?, attributes attributeDict: [String: String] = [:]) {
        guard elementName == "outline" else { return }
        if let xmlUrl = attributeDict["xmlUrl"], let url = URL(string: xmlUrl) {
            let title = attributeDict["text"] ?? attributeDict["title"] ?? url.host ?? "Untitled feed"
            let websiteURL = attributeDict["htmlUrl"].flatMap(URL.init(string:))
            feeds.append(OPMLParser.ImportedFeed(
                title: title,
                feedURL: url,
                websiteURL: websiteURL,
                category: categoryStack.last,
                sourceType: OPMLParser.sourceType(forOPMLType: attributeDict["type"])
            ))
            outlineStack.append(false)
        } else if let text = attributeDict["text"] {
            // Category outline (no xmlUrl): push for its children, and
            // record it even if it ends up holding no feed.
            if !categories.contains(text) { categories.append(text) }
            categoryStack.append(text)
            outlineStack.append(true)
        } else {
            outlineStack.append(false)
        }
    }

    func parser(_ parser: XMLParser, didEndElement elementName: String, namespaceURI: String?, qualifiedName qName: String?) {
        guard elementName == "outline" else { return }
        if outlineStack.popLast() == true {
            _ = categoryStack.popLast()
        }
    }

    func parser(_ parser: XMLParser, parseErrorOccurred parseError: Error) {
        self.parseError = parseError
    }
}
