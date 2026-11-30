import SwiftUI

/// Shared paper rows and chips. No decorative text: every label carries data.
///
/// Read state (2026-11-30, C group; 2026-11-30 细节轮): `isRead`
/// greys the row out — the title drops to `.secondary` (not just a
/// whole-row opacity cut, which washes out in dark mode) and the
/// whole-row opacity drops to 0.55. The data model is untouched:
/// callers pass `AppState.isRead(paper)`, which reads the same set
/// `recordRead` maintains for the unread counts.
struct PaperRowView: View {
    var paper: Paper
    var isDeepDive: Bool = false
    var isSaved: Bool = false
    var isRead: Bool = false

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            // Cover thumbnail, RSS only (Paper.imageURL, filled by
            // RSSClient from enclosure / media:content / media:thumbnail).
            // AsyncImage phases .empty/.failure render nothing at all, so
            // a missing or failed image never leaves a placeholder gap or
            // a broken frame in the row.
            if let imageURL = paper.imageURL {
                AsyncImage(url: imageURL) { phase in
                    if case .success(let image) = phase {
                        image.resizable().scaledToFill()
                            .frame(width: 64, height: 64)
                            .clipped()
                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }
                }
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .top, spacing: 8) {
                    Text(paper.title.isEmpty ? "标题未知" : paper.title)
                        .font(SFFont.paperTitle)
                        .fontWeight(isRead ? .light : .regular)
                        .foregroundStyle(isRead ? Color.secondary : SFColor.text)
                        .lineLimit(3)
                    Spacer(minLength: 4)
                    if isSaved {
                        Image(systemName: "bookmark.fill")
                            .foregroundStyle(.secondary)
                            .accessibilityLabel("已收藏")
                    }
                }
                if isDeepDive { DeepDiveBadge() }
                // Journal on its own line (max 2): a long journal name
                // used to squeeze the date / OA out of the row. Date and
                // OA live on the second line with the source name.
                // 与 Reader 头部（PaperHeaderView）一致的兜底文案：
                // 期刊 / 日期 / 作者缺失时显示“未知”，不留空白行。
                Text(paper.journal ?? "期刊未知").font(SFFont.journal).lineLimit(2)
                HStack(spacing: 6) {
                    // Source name (subscription title / feed name). Shown
                    // on its own only when it is not already the journal
                    // line above — RSS fills both from the same feed title.
                    if !paper.source.isEmpty, paper.source != paper.journal {
                        Text(paper.source).font(.caption).foregroundStyle(.secondary)
                    }
                    if let date = paper.publishedAt {
                        Text(SFDateFormatting.dateString(date)).font(.caption).foregroundStyle(.secondary)
                    } else {
                        Text("日期未知").font(.caption).foregroundStyle(.secondary)
                    }
                    if paper.openAccess {
                        Text("OA").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    }
                }
                if let abstract = paper.abstract, !abstract.isEmpty {
                    Text(abstract)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
                Text(paper.authorSummary.isEmpty ? "作者未知" : paper.authorSummary)
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                if !paper.keywords.isEmpty {
                    KeywordChipRow(keywords: Array(paper.keywords.prefix(3)))
                }
            }
        }
        .padding(SFSpacing.cardPadding)
        .glassCard()
        .opacity(isRead ? 0.55 : 1.0)
    }
}

struct KeywordChipRow: View {
    var keywords: [String]

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(keywords, id: \.self) { keyword in
                    Text(keyword)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(SFColor.tertiaryBackground, in: Capsule())
                }
            }
        }
    }
}

struct FeedStatusBadge: View {
    var status: FeedStatus

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(dotColor)
                .frame(width: 7, height: 7)
            Text(status.displayName).font(.caption)
        }
        .foregroundStyle(.secondary)
    }

    private var dotColor: Color {
        switch status {
        case .active: return .primary
        case .redirected: return .secondary
        case .notFound: return .primary.opacity(0.35)
        case .awaitingEmail: return .secondary
        case .paused: return .secondary
        case .unknown: return .secondary
        }
    }
}

struct SectionHeaderView: View {
    var title: String
    var subtitle: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(SFFont.sectionTitle)
            if let subtitle {
                Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
