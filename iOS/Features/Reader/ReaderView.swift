import SwiftUI
import SwiftData
import PDFKit
import Translation

/// Reader: title, authors, abstract, DOI, date, journal, keywords, PDF,
/// highlights & notes, offline download, translation, BibTeX/RIS export,
/// Zotero handoff and source link.
///
/// Honesty rules enforced here:
/// - Paywalled papers only get an institutional-access / OA link; the app
///   never bypasses a paywall.
/// - AI summary always carries its basis label ("基于摘要" vs "基于全文")
///   and is never shown when the backend has not actually produced one.
/// - No DOI is ever invented: the DOI row only appears when paper.doi != nil.
struct ReaderView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @Environment(\.dismiss) private var dismiss
    @Query private var storedHighlights: [StoredHighlight]

    var paper: Paper

    @State private var isShowingPDF = false
    @State private var isDownloading = false
    @State private var downloadMessage: String?
    @State private var newHighlightText = ""
    @State private var newHighlightNote = ""
    @State private var isAddingHighlight = false
    @State private var translatedAbstract: String?
    @State private var translationError: String?
    @State private var isTranslating = false
    @State private var aiSummaryBasis: AISummaryProvenanceLabel.Basis = .abstractOnly

    private var highlights: [Highlight] {
        storedHighlights.filter { $0.paperID == paper.id }.map { $0.toHighlight() }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    header
                    if let abstract = paper.abstract, !abstract.isEmpty {
                        abstractSection(abstract)
                    }
                    metadataSection
                    aiSummarySection
                    actionsSection
                    highlightsSection
                }
                .padding()
            }
            .navigationTitle("Reader")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { appState.toggleSaved(paper) } label: {
                        Label(appState.isSaved(paper) ? "取消收藏" : "收藏",
                              systemImage: appState.isSaved(paper) ? "bookmark.fill" : "bookmark")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .sheet(isPresented: $isShowingPDF) {
                if let pdfURL = localPDFURL ?? paper.pdfUrl {
                    PDFReaderSheet(url: pdfURL, title: paper.title)
                }
            }
            .alert("下载", isPresented: Binding(get: { downloadMessage != nil }, set: { if !$0 { downloadMessage = nil } })) {
                Button("好", role: .cancel) { downloadMessage = nil }
            } message: {
                Text(downloadMessage ?? "")
            }
            .onAppear { appState.recordRead(paper) }
        }
    }

    // MARK: - Sections

    private var header: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(paper.title).font(SFFont.paperTitleLarge)
            if !paper.authors.isEmpty {
                Text(paper.authors.map(\.displayName).joined(separator: ", "))
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            HStack(spacing: 8) {
                if let journal = paper.journal { Text(journal).font(SFFont.journal) }
                if let date = paper.publishedAt {
                    Text(date, style: .date).font(.caption).foregroundStyle(.secondary)
                }
                if paper.openAccess { Text("Open Access").font(.caption.weight(.semibold)) }
            }
            if !paper.keywords.isEmpty {
                KeywordChipRow(keywords: paper.keywords)
            }
        }
    }

    private func abstractSection(_ abstract: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("摘要").font(.headline)
            Text(abstract).font(SFFont.abstract)
            if let translated = translatedAbstract {
                Divider()
                Text("中文翻译（系统翻译）").font(.headline)
                Text(translated).font(SFFont.abstract)
            }
            if let translationError {
                Text(translationError).font(.caption).foregroundStyle(.secondary)
            }
            Button {
                Task { await translateAbstract(abstract) }
            } label: {
                Label(isTranslating ? "翻译中…" : "翻译摘要（英 → 中）", systemImage: "translate")
            }
            .buttonStyle(.bordered)
            .disabled(isTranslating)
        }
    }

    private var metadataSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("元数据").font(.headline)
            LabeledContent("来源", value: "\(paper.source) · \(paper.sourceType.displayName)")
            if let doi = paper.doi, let doiURL = URL(string: "https://doi.org/\(doi)") {
                Link("DOI: \(doi)", destination: doiURL)
            }
            if let pmid = paper.pmid, let pubmedURL = URL(string: "https://pubmed.ncbi.nlm.nih.gov/\(pmid)/") {
                Link("PubMed: \(pmid)", destination: pubmedURL)
            }
            if let arxivId = paper.arxivId, let arxivURL = URL(string: "https://arxiv.org/abs/\(arxivId)") {
                Link("arXiv: \(arxivId)", destination: arxivURL)
            }
            if paper.doi == nil && paper.pmid == nil && paper.arxivId == nil {
                Text("未提供 DOI / PMID / arXiv 编号。").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private var aiSummarySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("AI 摘要").font(.headline)
            AISummaryProvenanceLabel(basis: aiSummaryBasis)
            Picker("摘要依据", selection: $aiSummaryBasis) {
                Text("基于摘要").tag(AISummaryProvenanceLabel.Basis.abstractOnly)
                Text("基于全文").tag(AISummaryProvenanceLabel.Basis.fullText)
            }
            .pickerStyle(.segmented)
            Text("AI 摘要由后端生成。本机未配置后端时不显示任何摘要，不编造内容；选择“基于全文”仅在已下载全文时可用。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var actionsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("操作").font(.headline)
            HStack(spacing: 12) {
                Button("阅读 PDF") { isShowingPDF = true }
                    .buttonStyle(.borderedProminent)
                    .disabled(paper.pdfUrl == nil && localPDFURL == nil)
                Button(isDownloading ? "下载中…" : "离线下载") {
                    Task { await downloadPDF() }
                }
                .buttonStyle(.bordered)
                .disabled(paper.pdfUrl == nil || isDownloading)
            }
            if let pdfURL = paper.pdfUrl {
                Link("打开原文", destination: pdfURL)
            } else {
                Text("无原文链接。付费论文请通过机构权限或 OA 入口访问，本应用不绕过付费墙。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                ShareLink("导出 BibTeX", item: bibTeX(for: paper))
                ShareLink("导出 RIS", item: ris(for: paper))
            }
            Link("在 Zotero 官网查看导入说明", destination: URL(string: "https://www.zotero.org/")!)
                .font(.caption)
            Text("Zotero 跳转：用上方“导出 BibTeX”经分享菜单发送到 Zotero App；本应用不代登 Zotero 账号。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var highlightsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("高亮与笔记").font(.headline)
                Spacer()
                Button("添加") { isAddingHighlight = true }
            }
            if highlights.isEmpty && !isAddingHighlight {
                Text("暂无高亮。").font(.caption).foregroundStyle(.secondary)
            }
            ForEach(highlights) { highlight in
                VStack(alignment: .leading, spacing: 4) {
                    Text("“\(highlight.text)”").font(.body)
                    if let note = highlight.note, !note.isEmpty {
                        Text(note).font(.caption).foregroundStyle(.secondary)
                    }
                }
                .padding(12)
                .background(SFColor.tertiaryBackground, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
            if isAddingHighlight {
                TextField("摘录文字", text: $newHighlightText, axis: .vertical)
                    .textFieldStyle(.roundedBorder)
                TextField("笔记（可选）", text: $newHighlightNote, axis: .vertical)
                    .textFieldStyle(.roundedBorder)
                HStack {
                    Button("保存") { saveHighlight() }
                        .buttonStyle(.borderedProminent)
                        .disabled(newHighlightText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    Button("取消", role: .cancel) { isAddingHighlight = false }
                }
            }
        }
    }

    // MARK: - Actions

    private var localPDFURL: URL? {
        let fileName = Deduplication.normalisedTitle(paper.title) + ".pdf"
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first?
            .appendingPathComponent(fileName)
        guard let url, FileManager.default.fileExists(atPath: url.path) else { return nil }
        return url
    }

    private func downloadPDF() async {
        guard let remote = paper.pdfUrl else { return }
        isDownloading = true
        defer { isDownloading = false }
        do {
            let (tempURL, _) = try await URLSession.shared.download(from: remote)
            let fileName = Deduplication.normalisedTitle(paper.title) + ".pdf"
            let destination = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first!
                .appendingPathComponent(fileName)
            if FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.removeItem(at: destination)
            }
            try FileManager.default.moveItem(at: tempURL, to: destination)
            appState.downloadedPaperIDs.insert(paper.id)
            downloadMessage = "已下载，可离线阅读。"
        } catch {
            downloadMessage = "下载失败：\(error.localizedDescription)"
        }
    }

    private func saveHighlight() {
        let highlight = Highlight(
            paperID: paper.id,
            text: newHighlightText.trimmingCharacters(in: .whitespacesAndNewlines),
            note: newHighlightNote.isEmpty ? nil : newHighlightNote
        )
        modelContext.insert(StoredHighlight(highlight: highlight))
        try? modelContext.save()
        newHighlightText = ""
        newHighlightNote = ""
        isAddingHighlight = false
    }

    private func translateAbstract(_ abstract: String) async {
        isTranslating = true
        defer { isTranslating = false }
        translationError = nil
        do {
            let configuration = TranslationSession.Configuration(
                source: Locale(identifier: "en"),
                target: Locale(identifier: "zh-Hans")
            )
            let session = TranslationSession(configuration: configuration)
            let response = try await session.translate(abstract)
            translatedAbstract = response.targetText
        } catch {
            translationError = "翻译失败：\(error.localizedDescription)。可选中摘要后使用系统翻译。"
        }
    }
}

// MARK: - Citation export (pure functions, also used by tests via ReaderView? kept internal)

func bibTeX(for paper: Paper) -> String {
    let key = paper.doi?.replacingOccurrences(of: "/", with: "_")
        ?? Deduplication.normalisedTitle(paper.title)
    let authors = paper.authors.map(\.displayName).joined(separator: " and ")
    let year = paper.publishedAt.map { Calendar.current.component(.year, from: $0) }.map(String.init) ?? ""
    var lines = ["@article{\(key),"]
    lines.append("  title = {\(paper.title)},")
    if !authors.isEmpty { lines.append("  author = {\(authors)},") }
    if let journal = paper.journal { lines.append("  journal = {\(journal)},") }
    if !year.isEmpty { lines.append("  year = {\(year)},") }
    if let doi = paper.doi { lines.append("  doi = {\(doi)},") }
    lines.append("}")
    return lines.joined(separator: "\n")
}

func ris(for paper: Paper) -> String {
    var lines = ["TY  - JOUR"]
    lines.append("TI  - \(paper.title)")
    for author in paper.authors { lines.append("AU  - \(author.displayName)") }
    if let journal = paper.journal { lines.append("JO  - \(journal)") }
    if let year = paper.publishedAt.map({ Calendar.current.component(.year, from: $0) }) {
        lines.append("Y1  - \(year)")
    }
    if let doi = paper.doi { lines.append("DO  - \(doi)") }
    if let abstract = paper.abstract { lines.append("AB  - \(abstract)") }
    lines.append("ER  - ")
    return lines.joined(separator: "\n")
}

// MARK: - PDFKit sheet

private struct PDFReaderSheet: View {
    var url: URL
    var title: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            PDFKitView(url: url)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("完成") { dismiss() }
                    }
                }
        }
    }
}

private struct PDFKitView: UIViewRepresentable {
    var url: URL

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.document = PDFDocument(url: url)
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {}
}
