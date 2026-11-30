import SwiftUI
import UIKit

/// Export one paper to Obsidian (Group B, 2026-11-30), presented from
/// the Reader ••• menu.
///
/// The sheet shows the vault and the file name for confirmation BEFORE
/// anything opens: the default file name is "论文标题-年份.md" with
/// illegal filename characters stripped (same rule as the backend
/// `plugins/obsidian.py::sanitize_filename`). The Markdown body is
/// built locally by `ObsidianPaperExport` — same sections and same
/// "未提供" wording as the backend generator, so the note reads the
/// same whether it was built here or server-side. Export opens an
/// `obsidian://new` URL (vault + file + content); the backend never
/// writes into the vault, and no Key of any kind is ever put in the
/// note. When Obsidian is not installed `canOpenURL` says so first
/// and the sheet shows a Chinese reason instead of silently doing
/// nothing. After a successful open the sheet says to go look in
/// Obsidian — the app cannot confirm the note actually landed there.
struct ObsidianExportSheet: View {
    var paper: Paper
    var highlights: [Highlight]
    var paperNote: PaperNote?
    var interpretation: AIInterpretation?

    @State private var registry = PluginRegistry()
    @Environment(\.openURL) private var openURL
    @Environment(\.dismiss) private var dismiss

    @State private var vaultText = ""
    @State private var fileNameText = ""
    @State private var errorMessage: String?
    @State private var successMessage: String?
    @State private var didExport = false
    @State private var isExporting = false

    private var defaultFileName: String {
        ObsidianPaperExport.fileName(title: paper.title, year: paperYear)
    }

    private var paperYear: Int? {
        paper.publishedAt.map { Calendar.current.component(.year, from: $0) }
    }

    private var markdown: String {
        ObsidianPaperExport.markdown(
            paper: paper,
            highlights: highlights,
            note: paperNote?.body,
            interpretation: interpretation)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("导出到 Obsidian") {
                    TextField("Obsidian vault 名称", text: $vaultText)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Text("vault 名称是 Obsidian 左下角显示的名字。")
                        .font(.caption).foregroundStyle(.secondary)
                    TextField("文件名", text: $fileNameText)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Text("默认“论文标题-年份.md”；非法字符（/、\\、:、*、?、\"、<、>、|）会自动去掉。")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("内容预览") {
                    ScrollView {
                        Text(markdown)
                            .font(.system(.caption, design: .monospaced))
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: 320)
                }

                if let errorMessage {
                    Section {
                        Text(errorMessage).font(.caption).foregroundStyle(.red)
                    }
                }
                if let successMessage {
                    Section {
                        Text(successMessage).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("导出到 Obsidian")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    if didExport {
                        Button("完成") { dismiss() }
                    } else {
                        Button("导出") { export() }
                            .disabled(isExporting)
                    }
                }
            }
            .onAppear {
                vaultText = registry.plugins.first(where: { $0.id == "obsidian" })?.config["vault"] ?? ""
                fileNameText = defaultFileName
            }
        }
    }

    private func export() {
        // Double-tap guard: openURL + didExport flip are not atomic,
        // so a second tap before the state lands would open Obsidian twice.
        guard !isExporting else { return }
        isExporting = true
        defer { if !didExport { isExporting = false } }
        errorMessage = nil
        successMessage = nil
        let vault = vaultText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !vault.isEmpty else {
            errorMessage = "导出失败：未配置 Obsidian vault。请在上方填写 vault 名称，或去设置 → 插件 → Obsidian 里填写。"
            return
        }
        // Re-sanitise the user's edited name (they may have typed an
        // illegal character or dropped the .md suffix).
        let fileName = ObsidianPaperExport.fileName(title: fileNameText, year: nil)
        guard !markdown.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            errorMessage = "导出失败：笔记内容为空。"
            return
        }
        var components = URLComponents()
        components.scheme = "obsidian"
        components.host = "new"
        components.queryItems = [
            URLQueryItem(name: "vault", value: vault),
            URLQueryItem(name: "file", value: "ScholarFeed/\(fileName)"),
            URLQueryItem(name: "content", value: markdown),
        ]
        guard let url = components.url else {
            errorMessage = "导出失败：无法生成 Obsidian 链接，请检查 vault 名称与文件名。"
            return
        }
        // canOpenURL needs the obsidian scheme in
        // LSApplicationQueriesSchemes (Info.plist). Without the check,
        // tapping with Obsidian not installed silently does nothing.
        guard UIApplication.shared.canOpenURL(url) else {
            errorMessage = "未能打开 Obsidian：请确认已安装 Obsidian，再重试。"
            return
        }
        // Remember the vault for next time (same store the plugin page uses).
        registry.setConfig(id: "obsidian", key: "vault", value: vault)
        fileNameText = fileName
        openURL(url)
        didExport = true
        successMessage = "已在 Obsidian 里打开「\(fileName)」，请去 Obsidian 里查看。"
    }
}

// MARK: - Pure builders (same shape as Backend/plugins/obsidian.py)

/// Filename + Markdown for one paper's export. No network, no Key.
/// Missing paragraphs say "未提供" — nothing is invented.
enum ObsidianPaperExport {
    /// "论文标题-年份.md": illegal characters dropped, whitespace
    /// collapsed, trailing dots / spaces stripped, empty title falls
    /// back to "未命名论文", capped at 100 characters before ".md".
    /// A name the user already typed with ".md" keeps one suffix.
    static func fileName(title: String, year: Int?) -> String {
        var stem = title.trimmingCharacters(in: .whitespacesAndNewlines)
        if stem.hasSuffix(".md") { stem = String(stem.dropLast(3)) }
        let illegal = CharacterSet(charactersIn: "/\\:*?\"<>|")
            .union(.controlCharacters)
        stem = stem.unicodeScalars
            .filter { !illegal.contains($0) }
            .map { String($0) }.joined()
        stem = stem.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        while stem.hasSuffix(".") || stem.hasSuffix(" ") {
            stem = String(stem.dropLast())
        }
        if stem.isEmpty { stem = "未命名论文" }
        if let year { stem = "\(stem)-\(year)" }
        if stem.count > 100 { stem = String(stem.prefix(100)) }
        while stem.hasSuffix(".") || stem.hasSuffix(" ") {
            stem = String(stem.dropLast())
        }
        return "\(stem).md"
    }

    static func markdown(paper: Paper, highlights: [Highlight],
                         note: String?,
                         interpretation: AIInterpretation?) -> String {
        var lines: [String] = []
        let title = paper.title.trimmingCharacters(in: .whitespacesAndNewlines)
        lines.append("# \(title.isEmpty ? "未命名论文" : title)")
        lines.append("")
        let authors = paper.authors.map(\.displayName)
            .filter { !$0.isEmpty }.joined(separator: "、")
        lines.append("作者：\(authors.isEmpty ? "未提供" : authors)")
        let year = paper.publishedAt.map { Calendar.current.component(.year, from: $0) }
        lines.append("年份：\(year.map(String.init) ?? "未提供")")
        let doi = (paper.doi ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        lines.append("DOI：\(doi.isEmpty ? "未提供" : doi)")
        let link: String
        if !doi.isEmpty, let doiURL = DOIURL.url(for: doi) {
            link = doiURL.absoluteString
        } else if let pdfURL = paper.pdfUrl {
            link = pdfURL.absoluteString
        } else {
            link = "未提供"
        }
        lines.append("原文链接：\(link)")
        lines.append("")
        lines.append("## 摘要")
        lines.append("")
        let abstract = (paper.abstract ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        lines.append(abstract.isEmpty ? "未提供" : abstract)
        lines.append("")
        lines.append("## 高亮")
        lines.append("")
        if highlights.isEmpty {
            lines.append("未提供")
        } else {
            for highlight in highlights {
                let text = highlight.text.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !text.isEmpty else { continue }
                lines.append("- “\(text)”")
                if let note = highlight.note?.trimmingCharacters(in: .whitespacesAndNewlines),
                   !note.isEmpty {
                    lines.append("  - 笔记：\(note)")
                }
            }
        }
        lines.append("")
        lines.append("## 笔记")
        lines.append("")
        let noteText = (note ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        lines.append(noteText.isEmpty ? "未提供" : noteText)
        lines.append("")
        lines.append("## AI 解读")
        lines.append("")
        let fields: [(String, AIInterpretationField?)] = [
            ("研究问题", interpretation?.researchQuestion),
            ("逻辑链", interpretation?.logicChain),
            ("方法解读", interpretation?.methodDeepDive),
            ("验证方法", interpretation?.validationMethods),
            ("局限", interpretation?.limitations),
            ("可借鉴点", interpretation?.reusablePoints),
        ]
        for (label, field) in fields {
            lines.append("### \(label)")
            lines.append("")
            let text = (field?.text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            lines.append(text.isEmpty ? "未提供" : text)
            for quote in field?.quotes ?? [] {
                let clean = quote.trimmingCharacters(in: .whitespacesAndNewlines)
                if !clean.isEmpty { lines.append("> “\(clean)”") }
            }
            lines.append("")
        }
        return lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
    }
}
