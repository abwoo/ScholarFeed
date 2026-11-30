import Foundation

/// 用户可见错误的中文翻译 + 几个全库共用的小工具（2026-11-30，错误处理轮）。
///
/// 规则：用户可见文案里不许直接拼 `error.localizedDescription`——
/// 系统英文（URLError / DecodingError / NSError）会原样漏到界面上。
/// 所有 catch 点都走 `error.userFacingMessage`：先认 `LocalizedError`
/// 的中文 `errorDescription`（本库的 APIError / FeedError / AIClientError /
/// OPMLError / StoreError 都是中文），再按 URLError 码与解码失败映射中文，
/// 兜底一句通用中文，不把英文原文拼进去。

enum UserFacingError {
    static func message(for error: Error) -> String {
        if let localized = error as? LocalizedError,
           let description = localized.errorDescription,
           !description.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return description
        }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .timedOut:
                return "请求超时，请检查网络后重试。"
            case .notConnectedToInternet:
                return "无网络连接，请检查网络后重试。"
            case .networkConnectionLost:
                return "网络连接中断，请检查网络后重试。"
            case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed:
                return "无法连接到服务器，请检查网络或地址后重试。"
            case .badURL:
                return "地址无效，请检查后重试。"
            case .badServerResponse:
                return "服务器返回了无法识别的响应，请稍后重试。"
            case .cancelled:
                return "请求已取消。"
            case .appTransportSecurityRequiresSecureConnection:
                return "该地址使用不安全的 http，已被系统拦截，请改用 https 地址。"
            default:
                return "网络请求失败，请检查网络后重试。"
            }
        }
        if error is DecodingError {
            return "数据解析失败：服务器返回的内容格式不对，请稍后重试。"
        }
        return "操作失败，请稍后重试。"
    }
}

extension Error {
    /// 用户可见的中文错误原因。见 `UserFacingError` 的规则。
    var userFacingMessage: String { UserFacingError.message(for: self) }
}

/// DOI 链接：按段编码，`?` 与 `#` 也编码（`.urlPathAllowed` 不编码
/// 这两个字符，含它们的 DOI 会在 `?` / `#` 处被截断）。斜杠是 DOI
/// 的段分隔符，保留；每段内部的非法字符全部编码。
enum DOIURL {
    /// DOI 编码后的路径段：按 `/` 分段编码，`?` `#` 也编码，斜杠保留。
    /// 供后端 `/papers/{doi}` 这类路径拼接复用，不依赖后端 `:path` 兜底。
    static func encodedPath(for doi: String) -> String {
        let clean = doi.trimmingCharacters(in: .whitespacesAndNewlines)
        var allowed = CharacterSet.urlPathAllowed
        allowed.remove(charactersIn: "?#")
        return clean
            .components(separatedBy: "/")
            .map { $0.addingPercentEncoding(withAllowedCharacters: allowed) ?? $0 }
            .joined(separator: "/")
    }

    static func url(for doi: String) -> URL? {
        let clean = doi.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return nil }
        return URL(string: "https://doi.org/\(encodedPath(for: clean))")
    }
}

/// 含中文/空格等非法字符的完整 URL 字符串：先按原样构造，失败再把
/// 非 ASCII 与空格做百分号编码后重建（`:` `/` `?` `#` 等 URL 结构
/// 字符不动）。仍失败返回 nil，调用方给中文提示，不静默丢字段。
enum SafeURL {
    static func url(from string: String) -> URL? {
        let clean = string.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return nil }
        if let url = URL(string: clean) { return url }
        guard let encoded = clean.addingPercentEncoding(withAllowedCharacters: .urlFragmentAllowed),
              let url = URL(string: encoded) else { return nil }
        return url
    }
}

extension String {
    /// 解 HTML 实体：`&amp;` `&lt;` `&gt;` `&quot;` `&apos;` / `&#39;`
    /// 与十进制 / 十六进制数字实体。未知实体原样保留，不编内容。
    var htmlDecoded: String {
        var result = self
        let named: [String: String] = [
            "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": "\"",
            "&apos;": "'", "&#39;": "'", "&nbsp;": " ",
        ]
        for (entity, replacement) in named {
            result = result.replacingOccurrences(of: entity, with: replacement)
        }
        result = Self.decodeNumericEntities(result)
        return result
    }

    private static func decodeNumericEntities(_ text: String) -> String {
        guard text.contains("&#") else { return text }
        var result = text
        let pattern = "&#(x[0-9a-fA-F]+|[0-9]+);"
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        let matches = regex.matches(in: result, range: NSRange(result.startIndex..., in: result))
        for match in matches.reversed() {
            guard let fullRange = Range(match.range, in: result),
                  let codeRange = Range(match.range(at: 1), in: result) else { continue }
            let code = String(result[codeRange])
            let value: UInt32?
            if code.hasPrefix("x") || code.hasPrefix("X") {
                value = UInt32(code.dropFirst(), radix: 16)
            } else {
                value = UInt32(code, radix: 10)
            }
            if let value, let scalar = Unicode.Scalar(value) {
                result.replaceSubrange(fullRange, with: String(scalar))
            }
        }
        return result
    }

    /// 去 HTML 标签并解实体（RSS `<description>` 常是 CDATA 包的 HTML）：
    /// 标签换成空格再压空白，避免 `<p>甲</p><p>乙</p>` 粘成“甲乙”无分隔。
    var strippingHTML: String {
        let noTags = replacingOccurrences(
            of: "<[^>]+>", with: " ", options: .regularExpression)
        let decoded = noTags.htmlDecoded
        return decoded
            .components(separatedBy: .whitespacesAndNewlines)
            .filter { !$0.isEmpty }
            .joined(separator: " ")
    }
}
