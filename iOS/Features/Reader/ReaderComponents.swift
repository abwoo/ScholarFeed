import SwiftUI
import SwiftData
import PDFKit
import UIKit

// MARK: - 超时工具（Reader 加载超时根因修复，2026-11-30 真机反馈轮）
//
// 根因：Reader 的摘要加载（`loadSummary`）直接 `await` 后端请求，
// `APIClient.get` 用的是 `URLSession.shared`，请求上没设超时，
// 挂起时整页只有无限转圈，没有失败态、没有重试入口。
// 修法：所有网络加载都包一层 `withTimeout`，超时即抛中文错误，
// 各区（摘要 / AI 解读 / PDF / 下载）状态分开，一个卡住不拖垮整页。

enum ReaderTimeoutError: Error, LocalizedError {
    case timedOut(seconds: Double)

    var errorDescription: String? {
        switch self {
        case .timedOut(let seconds):
            return "加载超时（\(Int(seconds)) 秒无响应），请检查网络后重试。"
        }
    }
}

/// Race `operation` against a sleep: whichever finishes first wins, the
/// other is cancelled. The timeout error is a `ReaderTimeoutError`, whose
/// localized description is already Chinese, so callers can show it as-is.
func withTimeout<T: Sendable>(
    seconds: Double,
    operation: @escaping @Sendable () async throws -> T
) async throws -> T {
    try await withThrowingTaskGroup(of: T.self) { group in
        group.addTask { try await operation() }
        group.addTask {
            try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            throw ReaderTimeoutError.timedOut(seconds: seconds)
        }
        guard let result = try await group.next() else {
            throw ReaderTimeoutError.timedOut(seconds: seconds)
        }
        group.cancelAll()
        return result
    }
}

// MARK: - PaperHeaderView（标题区）
//
// 根因：原先标题/作者/日期/期刊是 `ReaderView.header` 里的内联 VStack，
// 缺字段时直接不渲染那一行：无作者、无期刊、无日期时留白乱、
// 长标题无换行约束。修法：独立组件，每种缺字段都有兜底文案，
// 长标题与作者行强制多行换行、不截断；标题与摘要支持系统选中。

struct PaperHeaderView: View {
    var paper: Paper

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            // Cover image, RSS only (Paper.imageURL). A missing or failed
            // image renders nothing — no placeholder, no broken frame.
            if let imageURL = paper.imageURL {
                AsyncImage(url: imageURL) { phase in
                    if case .success(let image) = phase {
                        image.resizable().scaledToFill()
                            .frame(maxWidth: .infinity)
                            .frame(height: 180)
                            .clipped()
                            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    }
                }
            }
            Text(paper.title.isEmpty ? "标题未知" : paper.title)
                .font(SFFont.paperTitleLarge)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            Text(authorLine)
                .font(.subheadline).foregroundStyle(.secondary)
                .lineLimit(3)
                .fixedSize(horizontal: false, vertical: true)
            // Journal on its own line (max 2), same as PaperRowView:
            // a long journal name used to squeeze the date out.
            Text(paper.journal ?? "期刊未知").font(SFFont.journal).lineLimit(2)
            HStack(spacing: 8) {
                if let date = paper.publishedAt {
                    Text(SFDateFormatting.dateString(date)).font(.caption).foregroundStyle(.secondary)
                } else {
                    Text("日期未知").font(.caption).foregroundStyle(.secondary)
                }
                if paper.openAccess { Text("OA").font(.caption.weight(.semibold)) }
            }
            if !paper.keywords.isEmpty {
                KeywordChipRow(keywords: paper.keywords)
            }
        }
    }

    /// 作者行兜底：无作者时显示“作者未知”，而不是直接少一行、
    /// 让标题与期刊行贴在一起。
    private var authorLine: String {
        guard !paper.authors.isEmpty else { return "作者未知" }
        return paper.authors.map(\.displayName).joined(separator: ", ")
    }
}

// MARK: - PaperMetaView（元信息区）

struct PaperMetaView: View {
    var paper: Paper

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("元数据").font(.headline)
            LabeledContent("来源", value: "\(paper.source) · \(paper.sourceType.displayName)")
            // Short label only (the full URL stays the link target):
            // a bare DOI/PMID/arXiv URL as the label wrapped and pushed
            // the row off-screen. Middle truncation keeps the tail visible.
            if let doi = paper.doi, let doiURL = DOIURL.url(for: doi) {
                Link("DOI：\(doi)", destination: doiURL)
                    .lineLimit(1).truncationMode(.middle)
            }
            if let pmid = paper.pmid, let pubmedURL = URL(string: "https://pubmed.ncbi.nlm.nih.gov/\(pmid)/") {
                Link("PubMed：\(pmid)", destination: pubmedURL)
                    .lineLimit(1).truncationMode(.middle)
            }
            if let arxivId = paper.arxivId, let arxivURL = URL(string: "https://arxiv.org/abs/\(arxivId)") {
                Link("arXiv：\(arxivId)", destination: arxivURL)
                    .lineLimit(1).truncationMode(.middle)
            }
            if paper.doi == nil && paper.pmid == nil && paper.arxivId == nil {
                Text("未提供 DOI / PMID / arXiv 编号。").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

// MARK: - AbstractView（摘要区）
//
// 根因：原先摘要缺失时整个 section 直接不渲染，用户看到的是
// 标题后直接跳到元数据，不知道是“没有摘要”还是“没加载出来”。
// 修法：缺摘要时明确显示“暂无摘要”，长摘要正常换行、可选中。

struct AbstractView: View {
    var abstract: String?
    var translatedAbstract: String?
    var translationError: String?
    var isTranslating: Bool
    var onTranslate: () -> Void
    // Select-to-highlight (UITextView bridge): the abstract renders in
    // HighlightableAbstractView when these are supplied, so a selection
    // saves straight to SwiftData. Nil callbacks keep the plain Text.
    // Plain closure types, matching HighlightableAbstractView and
    // FullTextSection — see the comment on that struct before typing
    // these @MainActor.
    var highlights: [Highlight] = []
    var onHighlightSelected: ((NSRange, String) -> Void)? = nil
    var onTapHighlight: ((Highlight) -> Void)? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("摘要").font(.headline)
            if let abstract, !abstract.isEmpty {
                if let onHighlightSelected {
                    HighlightableAbstractView(
                        text: abstract,
                        highlights: highlights,
                        onHighlightSelected: onHighlightSelected,
                        onTapHighlight: { highlight in onTapHighlight?(highlight) }
                    )
                } else {
                    Text(abstract)
                        .font(SFFont.abstract)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            } else {
                Text("暂无摘要。").font(SFFont.abstract).foregroundStyle(.secondary)
            }
            if let translated = translatedAbstract {
                Divider()
                Text("中文翻译（系统翻译）").font(.headline)
                Text(translated)
                    .font(SFFont.abstract)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            if let translationError {
                Text(translationError).font(.caption).foregroundStyle(.secondary)
            }
            if let abstract, !abstract.isEmpty {
                Button {
                    onTranslate()
                } label: {
                    Label(isTranslating ? "翻译中…" : "翻译摘要（英 → 中）", systemImage: "translate")
                }
                .buttonStyle(.bordered)
                .disabled(isTranslating)
            }
        }
    }
}

// MARK: - HighlightRowView（一条摘录 + 笔记，分开展示）

struct HighlightRowView: View {
    var highlight: Highlight
    var onEdit: () -> Void
    var onDelete: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("“\(highlight.text)”")
                .font(.body)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
            if let note = highlight.note, !note.isEmpty {
                Text(note)
                    .font(.caption).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text("暂无笔记").font(.caption).foregroundStyle(.tertiary)
            }
            HStack(spacing: 16) {
                Text(SFDateFormatting.dateString(highlight.createdAt))
                    .font(.caption2).foregroundStyle(.tertiary)
                Spacer()
                Button("编辑", action: onEdit).font(.caption)
                Button("删除", role: .destructive, action: onDelete).font(.caption)
            }
        }
        .padding(12)
        .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

// MARK: - HighlightEditorView（摘录 + 笔记编辑器）
//
// 根因：原先两个 `TextField(axis: .vertical)` 直接嵌在 ScrollView
// 的列表区里，无占位、无粘贴入口、无保存失败反馈，保存用
// `try?` 静默吞错。修法：独立编辑器，`TextEditor` 正常输入换行，
// 占位文案、剪贴板粘贴入口（SwiftUI 读不到 Text 的选中文本，
// 剪贴板是选中后建高亮的真实桥梁）、保存/取消分开，
// 空摘录时保存按钮禁用。

struct HighlightEditorView: View {
    var initialText: String
    var initialNote: String
    var onSave: (String, String?) -> Void
    var onCancel: () -> Void

    @State private var text: String
    @State private var note: String
    @FocusState private var focusedField: EditorField?

    private enum EditorField: Hashable {
        case text, note
    }

    init(initialText: String, initialNote: String, onSave: @escaping (String, String?) -> Void, onCancel: @escaping () -> Void) {
        self.initialText = initialText
        self.initialNote = initialNote
        self.onSave = onSave
        self.onCancel = onCancel
        _text = State(initialValue: initialText)
        _note = State(initialValue: initialNote)
    }

    private var trimmedText: String {
        text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("摘录").font(.headline)
            ZStack(alignment: .topLeading) {
                if text.isEmpty {
                    Text("粘贴或输入要摘录的文字…")
                        .font(.body).foregroundStyle(.tertiary)
                        .padding(.horizontal, 6).padding(.vertical, 8)
                }
                TextEditor(text: $text)
                    .focused($focusedField, equals: .text)
                    .frame(minHeight: 80)
                    .scrollContentBackground(.hidden)
            }
            .padding(4)
            .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            HStack {
                Button("从剪贴板粘贴") {
                    if let pasted = UIPasteboard.general.string, !pasted.isEmpty {
                        text = text.isEmpty ? pasted : text + "\n" + pasted
                    }
                }
                .buttonStyle(.bordered)
                .font(.caption)
                Text("备用：摘要里选不中的文字可从这里粘贴。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Text("笔记").font(.headline)
            ZStack(alignment: .topLeading) {
                if note.isEmpty {
                    Text("给这段摘录写点笔记（可选）…")
                        .font(.body).foregroundStyle(.tertiary)
                        .padding(.horizontal, 6).padding(.vertical, 8)
                }
                TextEditor(text: $note)
                    .focused($focusedField, equals: .note)
                    .frame(minHeight: 60)
                    .scrollContentBackground(.hidden)
            }
            .padding(4)
            .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            HStack {
                Button("保存") {
                    onSave(trimmedText, note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : note)
                }
                .buttonStyle(.borderedProminent)
                .disabled(trimmedText.isEmpty)
                Button("取消", role: .cancel, action: onCancel)
            }
        }
        .padding()
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("完成") { focusedField = nil }
            }
        }
    }
}

// MARK: - PaperNoteEditorView（整篇笔记）
//
// 根因：`PaperNote` 模型在 Models.swift 里存在，但从未被任何
// UI 或 Store 引用——整篇笔记功能根本不存在。修法：补
// `StoredPaperNote`（Store.swift）+ 本编辑器，笔记按文章存
// SwiftData，重启后还在；可保存、可删除。

struct PaperNoteEditorView: View {
    @Binding var noteText: String
    var hasSavedNote: Bool
    var saveMessage: String?
    var onSave: () -> Void
    var onDelete: () -> Void

    @FocusState private var isNoteFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("文章笔记").font(.headline)
            ZStack(alignment: .topLeading) {
                if noteText.isEmpty {
                    Text("给这篇文章写点笔记…")
                        .font(.body).foregroundStyle(.tertiary)
                        .padding(.horizontal, 6).padding(.vertical, 8)
                }
                TextEditor(text: $noteText)
                    .focused($isNoteFocused)
                    .frame(minHeight: 80)
                    .scrollContentBackground(.hidden)
            }
            .padding(4)
            .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            HStack {
                Button("保存笔记", action: onSave)
                    .buttonStyle(.borderedProminent)
                    .disabled(noteText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                if hasSavedNote {
                    Button("删除笔记", role: .destructive, action: onDelete)
                        .buttonStyle(.bordered)
                }
            }
            if let saveMessage {
                Text(saveMessage).font(.caption).foregroundStyle(.secondary)
            }
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("完成") { isNoteFocused = false }
            }
        }
    }
}

// MARK: - PDFReaderSheet（带加载态与失败态的 PDF 阅读器）
//
// 根因：原先 `PDFKitView.makeUIView` 里 `PDFDocument(url:)` 在主线程
// 同步拉远程 PDF：网络一慢整页卡死；链接失效时 `PDFDocument`
// 为 nil，`PDFView` 只剩空白页，没有任何提示；sheet 内容在
// pdfURL 为 nil 时是空 View，等于点了没反应。
// 修法：先经 `URLSession` 下载（20 秒…30 秒超时 + HTTP 状态检查），
// 再 `PDFDocument(data:)`；加载中显示进度，失败显示中文原因 + 重试。

struct PDFReaderSheet: View {
    var url: URL
    var title: String
    @Environment(\.dismiss) private var dismiss
    @State private var document: PDFDocument?
    @State private var loadError: String?
    @State private var loadAttempt = 0

    var body: some View {
        NavigationStack {
            Group {
                if let document {
                    PDFViewWrapper(document: document)
                } else if let loadError {
                    VStack(spacing: 12) {
                        Text(loadError)
                            .font(.body).foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                        Button("重试") { loadAttempt += 1 }
                            .buttonStyle(.borderedProminent)
                        Button("关闭") { dismiss() }
                            .buttonStyle(.bordered)
                    }
                    .padding()
                } else {
                    ProgressView("正在加载 PDF…")
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .task(id: loadAttempt) { await loadPDF() }
        }
    }

    private func loadPDF() async {
        loadError = nil
        document = nil
        do {
            let data = try await withTimeout(seconds: 30) {
                let (data, response) = try await URLSession.shared.data(from: url)
                if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                    throw ReaderPDFError.badStatus(http.statusCode)
                }
                return data
            }
            guard !data.isEmpty else { throw ReaderPDFError.emptyFile }
            guard let doc = PDFDocument(data: data) else { throw ReaderPDFError.unreadable }
            document = doc
        } catch {
            loadError = "PDF 加载失败：\(error.userFacingMessage)"
        }
    }
}

enum ReaderPDFError: Error, LocalizedError {
    case badStatus(Int)
    case emptyFile
    case unreadable

    var errorDescription: String? {
        switch self {
        case .badStatus(let code): return "服务器返回 HTTP \(code)，PDF 未能打开。"
        case .emptyFile: return "下载到的 PDF 为空文件。"
        case .unreadable: return "文件无法解析为 PDF，可能链接已失效或文件已损坏。"
        }
    }
}

private struct PDFViewWrapper: UIViewRepresentable {
    var document: PDFDocument

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.document = document
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {}
}
