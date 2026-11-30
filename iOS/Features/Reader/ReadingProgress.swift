import SwiftUI

/// 阅读进度与预计时间（2026-11-30，第三档 C 组）。
///
/// 两件事，分开存、分开算：
///
/// 1. 预计时间：纯函数，按全文/摘要字数算。中文约 400 字/分钟、
///    英文约 200 词/分钟；结果永远是估算，UI 上写
///    “约 X 分钟”，不写成准确数字、不写成承诺。
/// 2. 进度：UserDefaults 按 paperID 存（0–1 的滚动百分比 +
///    最后阅读时间），只存本地，不上传、不进后端、不做多设备同步。
///
/// 进度是“里程碑式”的，不是逐像素的（见 `ReadingProgressAnchor`）：
/// Reader 在 5 个锚点处记录进度，打开时 `ScrollViewReader` 滚回
/// 上次进度对应的最近锚点。读到底（进度 ≥ 0.95）标已读。

// MARK: - 预计时间（纯函数，可静态断言）

enum ReadingTimeEstimate {
    /// 中文阅读速度（字/分钟）、英文阅读速度（词/分钟）。
    /// 公开的常用估算口径，不是实测值，所以结果只能叫“估算”。
    static let chineseCharactersPerMinute = 400
    static let englishWordsPerMinute = 200

    /// 中文字符数：CJK 统一表意文字区（含扩展 A 与兼容区）。
    static func chineseCharacterCount(in text: String) -> Int {
        text.unicodeScalars.filter { scalar in
            (0x4E00...0x9FFF).contains(scalar.value)
                || (0x3400...0x4DBF).contains(scalar.value)
                || (0x20000...0x2A6DF).contains(scalar.value)
                || (0xF900...0xFAFF).contains(scalar.value)
        }.count
    }

    /// 英文词数：按空白切分后，含拉丁字母的 token 才算一个词
    /// （纯数字、标点、DOI 之类的 token 不算阅读词）。
    static func englishWordCount(in text: String) -> Int {
        text.components(separatedBy: .whitespacesAndNewlines).filter { token in
            token.unicodeScalars.contains { scalar in
                (0x41...0x5A).contains(scalar.value) || (0x61...0x7A).contains(scalar.value)
            }
        }.count
    }

    /// 预计分钟数（向上取整，至少 1 分钟）。空文本返回 nil：
    /// 没有正文时不编一个数字。
    static func estimatedMinutes(for text: String?) -> Int? {
        guard let text, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return nil
        }
        let chinese = chineseCharacterCount(in: text)
        let english = englishWordCount(in: text)
        let minutes = Double(chinese) / Double(chineseCharactersPerMinute)
            + Double(english) / Double(englishWordsPerMinute)
        return max(1, Int(ceil(minutes)))
    }

    /// UI 上显示的文案是“约 N 分钟”（“约”字本身就是估算的意思，
    /// 不再另加“（估算）”）。没有全文时返回 nil，
    /// 调用方显示“暂无全文，无法估算阅读时间。”而不是编数字。
    static func estimatedLabel(for text: String?) -> String? {
        guard let minutes = estimatedMinutes(for: text) else { return nil }
        return "约 \(minutes) 分钟"
    }
}

// MARK: - 进度（UserDefaults，按 paperID，本地 only）

enum ReadingProgress {
    /// 读到底的阈值：进度 ≥ 0.95 即标已读（不必精确滚到 1.0，
    /// 最后一屏的注脚/参考文献区不需要读完也算读完）。
    static let finishedThreshold = 0.95

    struct Entry: Codable {
        /// 0–1 的滚动百分比，写入时夹到 [0, 1]。
        var progress: Double
        var lastReadAt: Date

        init(progress: Double, lastReadAt: Date = Date()) {
            self.progress = min(1, max(0, progress))
            self.lastReadAt = lastReadAt
        }
    }

    private static func key(paperID: String) -> String {
        "scholarfeed.readingProgress.\(paperID)"
    }

    static func clamped(_ progress: Double) -> Double {
        min(1, max(0, progress))
    }

    static func load(paperID: String) -> Entry? {
        guard let data = UserDefaults.standard.data(forKey: key(paperID: paperID)),
              let entry = try? JSONDecoder().decode(Entry.self, from: data) else {
            return nil
        }
        return entry
    }

    static func progress(paperID: String) -> Double {
        load(paperID: paperID)?.progress ?? 0
    }

    static func lastReadAt(paperID: String) -> Date? {
        load(paperID: paperID)?.lastReadAt
    }

    /// 保存进度（同时刷新最后阅读时间）。只写本地 UserDefaults。
    static func save(paperID: String, progress: Double) {
        let entry = Entry(progress: progress)
        guard let data = try? JSONEncoder().encode(entry) else { return }
        UserDefaults.standard.set(data, forKey: key(paperID: paperID))
    }

    static func isFinished(paperID: String) -> Bool {
        progress(paperID: paperID) >= finishedThreshold
    }

    static func clear(paperID: String) {
        UserDefaults.standard.removeObject(forKey: key(paperID: paperID))
    }
}

// MARK: - 恢复锚点（ScrollViewReader 只能滚到离散锚点）

/// Reader 全文是纵向一列，没有逐像素的滚动百分比可读（也没有
/// GeometryReader 去量滚动偏移——长文 + UITextView 桥接里量高度
/// 又慢又不准）。所以进度按 5 个锚点记录：Reader 在每个锚点处
/// `.onAppear` 时把进度记到这个里程碑；打开时滚回上次进度对应
/// 的最近锚点。诚实边界：恢复位置是“附近”，不是精确到行的上次
/// 位置；超长全文用普通 Text 显示时锚点不变，仍是这 5 个。
enum ReadingProgressAnchor: String, CaseIterable {
    case top = "reading-progress-top"
    case quarter = "reading-progress-quarter"
    case half = "reading-progress-half"
    case threeQuarters = "reading-progress-three-quarters"
    case bottom = "reading-progress-bottom"

    /// 该锚点代表的进度。
    var progress: Double {
        switch self {
        case .top: return 0
        case .quarter: return 0.25
        case .half: return 0.5
        case .threeQuarters: return 0.75
        case .bottom: return 1.0
        }
    }

    /// 上次进度对应的锚点：不超过该进度的最大里程碑（例如进度
    /// 0.6 对应 half，不虚报到 threeQuarters）。
    static func anchor(for progress: Double) -> ReadingProgressAnchor {
        let clamped = ReadingProgress.clamped(progress)
        return allCases.filter { $0.progress <= clamped }.max(by: { $0.progress < $1.progress })
            ?? .top
    }
}

// MARK: - 进度条 + 预计时间（Reader 顶部）

/// Reader 顶部一行：预计时间（“约 N 分钟”）+ 进度条 +
/// 已读百分比；进度 ≥ 0.95 时显示“已读完”。没有正文时不编
/// 预计时间，显示无法估算的原因。
struct ReadingProgressHeaderView: View {
    var paperID: String
    /// 摘要 + 已缓存全文拼起来的文本（Reader 算好传进来；全文
    /// 还没加载时只有摘要，估算只按摘要算——这是估算的边界，
    /// 文案里的“约”字已经写明了这一点）。
    var text: String?
    var progress: Double

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if let label = ReadingTimeEstimate.estimatedLabel(for: text) {
                    Text(label)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text("暂无全文，无法估算阅读时间。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                if progress >= ReadingProgress.finishedThreshold {
                    Text("已读完")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else if progress > 0 {
                    Text("已读 \(Int(progress * 100))%")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            ProgressView(value: ReadingProgress.clamped(progress))
                .accessibilityLabel("阅读进度 \(Int(ReadingProgress.clamped(progress) * 100))%")
        }
    }
}
