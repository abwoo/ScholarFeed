import CryptoKit
import Foundation

/// RFC 4122 UUID version 5 (SHA-1, name-based), mirroring Python's
/// `uuid.uuid5(namespace, name)` so iOS and the backend derive the *same*
/// stable id from the same string. That is what makes an OPML re-import
/// a no-op instead of minting fresh ids: the id comes from the feed URL
/// (or the group name), not from `UUID()`, so the same file imported
/// twice yields the same ids twice — on either side, with no round-trip.
///
/// Verified against Python vectors (see StableIDTests):
/// `uuid5(NAMESPACE_URL, "scholarfeed:subscription:url:https://www.nature.com/nature.rss")`
/// is `4befaf75-ee38-54b9-bc17-c12fbac784d1` on both sides.
enum UUIDv5 {
    /// UUID namespace for URLs (RFC 4122): 6ba7b811-9dad-11d1-80b4-00c04fd430c8.
    /// Same constant as Python's `uuid.NAMESPACE_URL`, used by the
    /// backend's `subscription_uuid` / `subscription_uuid_for_url`.
    static let namespaceURL = UUID(uuidString: "6ba7b811-9dad-11d1-80b4-00c04fd430c8")!

    /// uuid5(namespace, name): SHA-1(namespace bytes + name UTF-8),
    /// first 16 bytes, with the version (5) and variant bits set.
    static func uuid(namespace: UUID = namespaceURL, name: String) -> UUID {
        let ns = namespace.uuid
        var data = Data([ns.0, ns.1, ns.2, ns.3, ns.4, ns.5, ns.6, ns.7,
                         ns.8, ns.9, ns.10, ns.11, ns.12, ns.13, ns.14, ns.15])
        data.append(Data(name.utf8))
        let digest = Insecure.SHA1.hash(data: data)
        var bytes = Array(digest.prefix(16))
        bytes[6] = (bytes[6] & 0x0F) | 0x50  // version 5
        bytes[8] = (bytes[8] & 0x3F) | 0x80  // RFC 4122 variant
        return UUID(uuid: (bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5],
                           bytes[6], bytes[7], bytes[8], bytes[9], bytes[10], bytes[11],
                           bytes[12], bytes[13], bytes[14], bytes[15]))
    }
}

extension Subscription {
    /// Stable id for a feed URL — the same derivation as the backend's
    /// `subscription_uuid_for_url` (uuid5, namespace URL,
    /// `"scholarfeed:subscription:url:<normalised URL>"`). Use this
    /// whenever a Subscription is created from a feed URL (OPML import,
    /// Add Feed) so the same URL always maps to the same id and a
    /// re-import dedups on the id itself. Subscriptions without a feed
    /// URL (DOI / journal / keyword trackers) have no stable key and
    /// keep a random `UUID()`.
    static func uuid(forFeedURL url: URL) -> UUID {
        UUIDv5.uuid(name: "scholarfeed:subscription:url:\(normalisedFeedURLString(url))")
    }

    /// Normalisation must match the backend's `normalize_feed_url`
    /// exactly: trim whitespace, lowercase scheme and host, keep path /
    /// query / fragment (including case) verbatim. It agrees with the
    /// backend for URLs without characters that need different
    /// percent-encoding on the two sides; feed URLs in practice have none.
    static func normalisedFeedURLString(_ url: URL) -> String {
        let raw = url.absoluteString.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: raw) else { return raw }
        components.scheme = components.scheme?.lowercased()
        components.host = components.host?.lowercased()
        return components.string ?? raw
    }
}

extension Collection {
    /// Stable id for a group name — the same derivation as the backend's
    /// `collection_uuid` (uuid5, namespace URL,
    /// `"scholarfeed:collection:<name>"`). The same OPML category always
    /// maps to the same Collection id, so groups survive re-imports and
    /// match the backend's StoredCollection rows without a round-trip.
    static func uuid(forName name: String) -> UUID {
        UUIDv5.uuid(name: "scholarfeed:collection:\(name)")
    }
}
