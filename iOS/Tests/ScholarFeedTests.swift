import XCTest
import Foundation

/// Logic tests for ScholarFeed Core. The test target compiles Core/ directly
/// (no @testable import of the app target), so these cover pure logic only:
/// OPML parsing, deduplication, search — plus an OPML export round-trip.

final class OPMLParserTests: XCTestCase {

    private let sampleOPML = """
    <?xml version="1.0" encoding="UTF-8"?>
    <opml version="2.0">
      <head><title>OPML test</title></head>
      <body>
        <outline text="Core Journals">
          <outline text="Nature Neuroscience" type="rss" xmlUrl="https://www.nature.com/neuro.rss" htmlUrl="https://www.nature.com/neuro"/>
          <outline text="Nature" type="rss" xmlUrl="https://www.nature.com/nature.rss" htmlUrl="https://www.nature.com"/>
        </outline>
        <outline text="Preprints">
          <outline text="eLife" type="rss" xmlUrl="https://observer.elifesciences.org/report/latest-articles"/>
        </outline>
      </body>
    </opml>
    """

    func testParsesFeedsWithCategories() throws {
        let feeds = try OPMLParser.parse(Data(sampleOPML.utf8))
        XCTAssertEqual(feeds.count, 3)
        XCTAssertEqual(feeds[0].title, "Nature Neuroscience")
        XCTAssertEqual(feeds[0].category, "Core Journals")
        XCTAssertEqual(feeds[0].feedURL.absoluteString, "https://www.nature.com/neuro.rss")
        XCTAssertEqual(feeds[2].title, "eLife")
        XCTAssertEqual(feeds[2].category, "Preprints")
    }

    func testCategorySurvivesMultipleFeedsInSameGroup() throws {
        // Regression test: a feed's closing tag must not pop its category.
        let feeds = try OPMLParser.parse(Data(sampleOPML.utf8))
        XCTAssertEqual(feeds[1].category, "Core Journals")
    }

    func testEmptyOPMLThrows() {
        let empty = """
        <?xml version="1.0"?><opml version="2.0"><body></body></opml>
        """
        XCTAssertThrowsError(try OPMLParser.parse(Data(empty.utf8)))
    }

    func testExportRoundTripPreservesTitlesAndURLs() throws {
        let feeds = try OPMLParser.parse(Data(sampleOPML.utf8))
        let (collections, subscriptions) = OPMLParser.subscriptions(from: feeds)
        XCTAssertEqual(collections.count, 2)
        XCTAssertEqual(subscriptions.count, 3)
        let exported = OPMLParser.export(collections: collections, subscriptions: subscriptions)
        XCTAssertTrue(exported.contains("Nature Neuroscience"))
        XCTAssertTrue(exported.contains("https://www.nature.com/neuro.rss"))
        XCTAssertTrue(exported.contains("Core Journals"))
        // Re-parse the export: same feed count.
        let reparsed = try OPMLParser.parse(Data(exported.utf8))
        XCTAssertEqual(reparsed.count, 3)
    }
}

final class StableIDTests: XCTestCase {
    /// Cross-checked against Python `uuid.uuid5(uuid.NAMESPACE_URL, name)`
    /// (Backend/tests/test_enrich_writer_collections.py): the same name
    /// string must give the same UUID on both sides, or backend/iOS
    /// dedup silently diverges.

    func testSubscriptionUUIDMatchesBackendVector() {
        let url = URL(string: "https://www.nature.com/nature.rss")!
        XCTAssertEqual(Subscription.uuid(forFeedURL: url),
                       UUID(uuidString: "4befaf75-ee38-54b9-bc17-c12fbac784d1"))
        XCTAssertEqual(Subscription.uuid(forFeedURL: URL(string: "https://a.example/feed.xml")!),
                       UUID(uuidString: "043f4bf8-0010-5b1b-8629-6ffe99d1bed7"))
    }

    func testSubscriptionUUIDNormalisesSchemeAndHost() {
        let lower = Subscription.uuid(forFeedURL: URL(string: "https://www.nature.com/nature.rss")!)
        let upper = Subscription.uuid(forFeedURL: URL(string: "HTTPS://WWW.NATURE.COM/nature.rss")!)
        XCTAssertEqual(lower, upper)
    }

    func testSubscriptionUUIDDiffersPerURL() {
        let a = Subscription.uuid(forFeedURL: URL(string: "https://a.example/feed.xml")!)
        let b = Subscription.uuid(forFeedURL: URL(string: "https://b.example/rss")!)
        XCTAssertNotEqual(a, b)
    }

    func testCollectionUUIDMatchesBackendVector() {
        XCTAssertEqual(Collection.uuid(forName: "EEG"),
                       UUID(uuidString: "f7bdfd9f-3abd-5148-b32c-27d2f7c541c8"))
        XCTAssertEqual(Collection.uuid(forName: "AI"),
                       UUID(uuidString: "1725b462-39a6-548e-bc20-f74f6eedc64a"))
    }

    func testOPMLReimportYieldsSameIDs() throws {
        let opml = """
        <?xml version="1.0"?><opml version="2.0"><body>
        <outline text="EEG"><outline text="A" type="rss" xmlUrl="https://a.example/feed.xml"/></outline>
        <outline text="AI"><outline text="B" type="rss" xmlUrl="https://b.example/rss"/></outline>
        </body></opml>
        """
        let feeds = try OPMLParser.parse(Data(opml.utf8))
        let first = OPMLParser.subscriptions(from: feeds)
        let second = OPMLParser.subscriptions(from: feeds)
        XCTAssertEqual(first.collections.map(\.id), second.collections.map(\.id))
        XCTAssertEqual(first.subscriptions.map(\.id), second.subscriptions.map(\.id))
        // The subscription id is the URL-stable one, not a fresh random UUID.
        XCTAssertEqual(first.subscriptions[0].id,
                       UUID(uuidString: "043f4bf8-0010-5b1b-8629-6ffe99d1bed7"))
    }

    func testDuplicateURLInOneFileIsKeptOnce() {
        let feeds = [
            OPMLParser.ImportedFeed(title: "A", feedURL: URL(string: "https://a.example/feed.xml")!, websiteURL: nil, category: "EEG"),
            OPMLParser.ImportedFeed(title: "A again", feedURL: URL(string: "https://a.example/feed.xml")!, websiteURL: nil, category: "AI"),
        ]
        let (collections, subscriptions) = OPMLParser.subscriptions(from: feeds)
        XCTAssertEqual(subscriptions.count, 1)
        XCTAssertEqual(subscriptions[0].collectionID, collections.first(where: { $0.name == "EEG" })?.id)
    }
}

final class DeduplicationTests: XCTestCase {

    private func paper(id: String, doi: String? = nil, arxivId: String? = nil, title: String = "T") -> Paper {
        Paper(id: id, title: title, authors: [], doi: doi, pmid: nil, arxivId: arxivId,
              journal: nil, publishedAt: nil, abstract: nil, keywords: [],
              source: "test", sourceType: .rss, openAccess: false, pdfUrl: nil, versions: [])
    }

    func testSameDOIDeduplicatesDespiteDifferentIDs() {
        let a = paper(id: "rss-1", doi: "10.1038/s41593-0001", title: "Alpha")
        let b = paper(id: "crossref-2", doi: "10.1038/S41593-0001 ", title: "Alpha, different casing")
        XCTAssertEqual(Deduplication.deduplicate([a, b]).count, 1)
    }

    func testDifferentDOIsAreKept() {
        let a = paper(id: "1", doi: "10.1038/a", title: "Alpha")
        let b = paper(id: "2", doi: "10.1038/b", title: "Beta")
        XCTAssertEqual(Deduplication.deduplicate([a, b]).count, 2)
    }

    func testTitleFallbackDeduplicatesWhenNoIdentifiers() {
        let a = paper(id: "1", title: "Closed-loop BCI decoding!")
        let b = paper(id: "2", title: "closed loop bci decoding")
        XCTAssertEqual(Deduplication.deduplicate([a, b]).count, 1)
    }

    func testArXivIDBeatsTitle() {
        let a = paper(id: "1", arxivId: "2401.12345", title: "Alpha")
        let b = paper(id: "2", arxivId: "2401.12345", title: "Totally different title")
        XCTAssertEqual(Deduplication.deduplicate([a, b]).count, 1)
    }

    func testOrderIsPreserved() {
        let papers = (1...5).map { paper(id: "\($0)", doi: "10.0/\($0)", title: "P\($0)") }
        let result = Deduplication.deduplicate(papers)
        XCTAssertEqual(result.map(\.id), ["1", "2", "3", "4", "5"])
    }
}

final class SearchEngineTests: XCTestCase {

    private var corpus: [Paper] {
        [
            Paper(id: "1", title: "Closed-loop BCI decoding with EEG", authors: [Author(givenName: "Li", familyName: "Wei", affiliation: nil, orcid: nil)],
                  doi: nil, pmid: nil, arxivId: nil, journal: "Nature Neuroscience", publishedAt: Date(),
                  abstract: "Motor imagery decoding.", keywords: ["BCI", "EEG"], source: "x", sourceType: .rss,
                  openAccess: true, pdfUrl: nil, versions: []),
            Paper(id: "2", title: "Sleep staging from wearables", authors: [],
                  doi: nil, pmid: nil, arxivId: nil, journal: "Sleep", publishedAt: Date().addingTimeInterval(-86400),
                  abstract: "Sleep stage classification with EEG.", keywords: ["sleep"], source: "x", sourceType: .rss,
                  openAccess: false, pdfUrl: nil, versions: []),
        ]
    }

    func testTitleMatchRanksFirst() {
        let results = SearchEngine.search("closed-loop BCI", in: corpus)
        XCTAssertEqual(results.count, 1)
        XCTAssertEqual(results.first?.paper.id, "1")
    }

    func testANDSemantics() {
        // "EEG sleep" must match a paper containing BOTH tokens.
        let results = SearchEngine.search("EEG sleep", in: corpus)
        XCTAssertEqual(results.map(\.paper.id), ["2"])
    }

    func testNoMatchReturnsEmpty() {
        XCTAssertTrue(SearchEngine.search("quantum", in: corpus).isEmpty)
    }

    func testEmptyQueryReturnsEmpty() {
        XCTAssertTrue(SearchEngine.search("   ", in: corpus).isEmpty)
    }

    func testJournalMatchWorks() {
        let results = SearchEngine.search("Nature Neuroscience", in: corpus)
        XCTAssertEqual(results.map(\.paper.id), ["1"])
    }
}
