import Foundation

/// 统一的日期显示（2026-11-30，术语/日期一致性收尾）。
///
/// 规则（注意：`.abbreviated` / `.shortened` 是新 `FormatStyle` 的成员，
/// 不是 `DateFormatter.Style` 的——`DateFormatter.Style` 只有
/// `.none` / `.short` / `.medium` / `.long` / `.full`，旧写法在
/// Xcode 26 下编不过。本文件统一走 `date.formatted(...)` + 强制 `zh_CN`）：
/// - 发表/加入/提问等纯日期一律用 `dateString`：`.abbreviated` + 强制 `zh_CN`
///   （不用系统 locale，也不走 `Text(date, style: .date)` 的默认格式）。
/// - “上次检查 / 最近同步 / 更新于”这类时间戳用 `relativeTimestamp`：
///   当日内的只显示时间，跨日的带日期（同样 `.abbreviated` + 强制 `zh_CN`）。
/// - Zotero 冲突时间是原始 ISO 字符串：`displayString(for:)` 先解析为
///   `Date` 再按同一规则渲染，解析失败才回退显示原文。
enum SFDateFormatting {
    private static let zhCN = Locale(identifier: "zh_CN")

    /// 纯日期：`2026年11月30日`。
    static func dateString(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(date: .abbreviated, time: .omitted).locale(zhCN))
    }

    /// 时间戳：当日内的只显示时间（如 `20:18`），跨日的带日期
    /// （如 `2026年11月29日 20:18`）。
    static func relativeTimestamp(_ date: Date, now: Date = Date()) -> String {
        if Calendar.current.isDate(date, inSameDayAs: now) {
            return date.formatted(Date.FormatStyle(date: .omitted, time: .shortened).locale(zhCN))
        }
        return date.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened).locale(zhCN))
    }

    /// 解析 ISO 8601 字符串（Zotero `dateModified` 与本地 `updatedAt`
    /// 都是这个格式）。解析失败返回 nil，调用方回退显示原文。
    static func date(from rawString: String) -> Date? {
        let iso = ISO8601DateFormatter()
        if let date = iso.date(from: rawString) { return date }
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = iso.date(from: rawString) { return date }
        for format in ["yyyy-MM-dd'T'HH:mm:ssZ", "yyyy-MM-dd'T'HH:mm:ss",
                       "yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd"] {
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.dateFormat = format
            if let date = formatter.date(from: rawString) { return date }
        }
        return nil
    }

    /// 原始时间字符串按统一规则渲染，解析失败回退显示原文。
    static func displayString(for rawString: String) -> String {
        guard let date = date(from: rawString) else { return rawString }
        return relativeTimestamp(date)
    }
}
