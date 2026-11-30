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
    }

    /// Parses OPML data into feeds, preserving document order and grouping
    /// each feed under its nearest enclosing category outline.
    static func parse(_ data: Data) throws -> [ImportedFeed] {
        let parser = OPMLXMLParser(data: data)
        let feeds = try parser.parseDocument()
        guard !feeds.isEmpty else { throw OPMLError.noFeedsFound }
        return feeds
    }

    /// Converts parsed feeds into app subscriptions, one collection per
    /// OPML category. Callers persist the returned values.
    ///
    /// Ids are stable, not random: a collection's id is uuid5 of its
    /// category name and a subscription's id is uuid5 of its feed URL
    /// (see Core/UUIDv5.swift — same derivation as the backend), so
    /// importing the same file twice yields the same ids twice and the
    /// store upsert turns the second import into a no-op. A feed URL
    /// that appears twice in one file (e.g. under two categories) is
    /// kept once, under its first category.
    static func subscriptions(from feeds: [ImportedFeed]) -> (collections: [Collection], subscriptions: [Subscription]) {
        var collections: [Collection] = []
        var collectionIDs: [String: UUID] = [:]
        var subscriptions: [Subscription] = []
        var seenSubscriptionIDs: Set<UUID> = []

        for feed in feeds {
            let category = feed.category ?? "Uncategorised"
            let collectionID: UUID
            if let existing = collectionIDs[category] {
                collectionID = existing
            } else {
                let collection = Collection(id: Collection.uuid(forName: category),
                                            name: category, sortOrder: collections.count)
                collectionIDs[category] = collection.id
                collections.append(collection)
                collectionID = collection.id
            }
            let subscriptionID = Subscription.uuid(forFeedURL: feed.feedURL)
            guard !seenSubscriptionIDs.contains(subscriptionID) else { continue }
            seenSubscriptionIDs.insert(subscriptionID)
            subscriptions.append(Subscription(
                id: subscriptionID,
                title: feed.title,
                feedURL: feed.feedURL,
                websiteURL: feed.websiteURL,
                sourceType: .rss,
                collectionID: collectionID
            ))
        }
        return (collections, subscriptions)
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
                let url = sub.feedURL?.absoluteString ?? ""
                let site = sub.websiteURL?.absoluteString ?? ""
                lines.append("      <outline text=\"\(escape(sub.title))\" type=\"rss\" xmlUrl=\"\(escape(url))\" htmlUrl=\"\(escape(site))\"/>")
            }
            lines.append("    </outline>")
        }
        // Subscriptions without a collection.
        let ungrouped = subscriptions.filter { $0.collectionID == nil }
        for sub in ungrouped {
            let url = sub.feedURL?.absoluteString ?? ""
            lines.append("    <outline text=\"\(escape(sub.title))\" type=\"rss\" xmlUrl=\"\(escape(url))\"/>")
        }
        lines.append("  </body>")
        lines.append("</opml>")
        return lines.joined(separator: "\n")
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
    private var categoryStack: [String] = []
    /// Parallel stack: true when the matching `<outline>` opened a category
    /// (no xmlUrl), false when it was a feed leaf. End tags pop both stacks,
    /// so a feed's end tag never pops its enclosing category.
    private var outlineStack: [Bool] = []
    private var parseError: Error?

    init(data: Data) { self.data = data }

    func parseDocument() throws -> [OPMLParser.ImportedFeed] {
        let parser = XMLParser(data: data)
        parser.delegate = self
        guard parser.parse() else {
            throw OPMLParser.OPMLError.invalidXML(parseError?.localizedDescription ?? parser.parserError?.localizedDescription ?? "unknown error")
        }
        if let error = parseError { throw error }
        return feeds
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
                category: categoryStack.last
            ))
            outlineStack.append(false)
        } else if let text = attributeDict["text"] {
            // Category outline (no xmlUrl): push for its children.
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
