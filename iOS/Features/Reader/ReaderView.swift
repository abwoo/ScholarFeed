import SwiftUI
import SwiftData
import PDFKit
import SafariServices
@preconcurrency import Translation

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
    @State private var translationConfig: TranslationSession.Configuration?
    @State private var paperSummary: PaperSummary?
    @State private var isLoadingSummary = false
    @State private var summaryError: String?
    // AI 解读（2026-11-30，A 组）：只手动触发。点“AI 解读”才跑，没点
    // 不跑、不自动、不后台跑；结果按论文 id + 引擎缓存进 UserDefaults，
    // 重复点开直接读缓存，不重复调用、不重复花钱。
    @State private var aiInterpretation: AIInterpretation?
    @State private var aiInterpretationEngine: AIEngine?
    @State private var isLoadingInterpretation = false
    @State private var interpretationError: String?
    @State private var isShowingEnginePicker = false
    @State private var forceRefreshInterpretation = false
    @State private var isShowingSafari = false
    @State private var safariURL: URL?

    /// The article itself (not an export): DOI first, else the PDF / feed
    /// link. Nil when the paper has neither — nothing is invented.
    private var articleURL: URL? {
        if let doi = paper.doi, !doi.isEmpty, let url = URL(string: "https://doi.org/\(doi)") {
            return url
        }
        return paper.pdfUrl
    }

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
                    aiInterpretationSection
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
            .sheet(isPresented: $isShowingSafari) {
                if let safariURL {
                    SafariView(url: safariURL)
                        .ignoresSafeArea()
                }
            }
            .alert("下载", isPresented: Binding(get: { downloadMessage != nil }, set: { if !$0 { downloadMessage = nil } })) {
                Button("好", role: .cancel) { downloadMessage = nil }
            } message: {
                Text(downloadMessage ?? "")
            }
            .onAppear {
                appState.recordRead(paper)
                loadCachedInterpretation()
            }
            .confirmationDialog("选择解读引擎", isPresented: $isShowingEnginePicker, titleVisibility: .visible) {
                ForEach(AIConfigStore.load().enabledEngines, id: \.self) { engine in
                    Button(engine.displayName) {
                        Task { await runInterpretation(engine: engine) }
                    }
                }
                Button("取消", role: .cancel) {}
            } message: {
                Text("设备端只做短摘要与关键点；通用 API 模型做结构化深讲。")
            }
            .task { await loadSummary() }
            .translationTask(translationConfig) { session in
                let textToTranslate = await MainActor.run { () -> String? in
                    guard let abstract = paper.abstract, !abstract.isEmpty else { return nil }
                    isTranslating = true
                    translationError = nil
                    return abstract
                }
                guard let textToTranslate else { return }
                do {
                    let response = try await session.translate(textToTranslate)
                    await MainActor.run {
                        translatedAbstract = response.targetText
                        isTranslating = false
                    }
                } catch {
                    await MainActor.run {
                        translationError = "翻译失败：\(error.localizedDescription)。可选中摘要后使用系统翻译。"
                        isTranslating = false
                    }
                }
            }
        }
    }

    // MARK: - Sections

    private var header: some View {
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
                triggerTranslation()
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

    // Extractive summary from GET /api/v1/papers/{id}/summary (B group,
    // 2026-11-30): abstract-only, sentences copied from the abstract, no
    // external LLM, nothing invented. Any failure -- backend unconfigured,
    // paper not found (404), no abstract -- shows "摘要暂不可用" and
    // nothing else. The basis picker is gone on purpose: the endpoint is
    // abstract-only, so offering "基于全文" would be a lie.
    private var aiSummarySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("AI 摘要").font(.headline)
            AISummaryProvenanceLabel()
            if isLoadingSummary {
                ProgressView("正在生成摘要…")
                    .font(.caption)
            } else if let summary = paperSummary {
                summaryRow(label: "研究问题", text: summary.researchQuestion)
                summaryRow(label: "方法", text: summary.method)
                summaryRow(label: "结果", text: summary.result)
                summaryRow(label: "局限", text: summary.limitations)
                Text("抽取式摘要，仅复用摘要中的原句，未读全文，不调用外部模型。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else if let summaryError {
                Text(summaryError).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func summaryRow(label: String, text: String) -> some View {
        if !text.isEmpty {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(.subheadline.weight(.semibold))
                Text(text).font(.body)
            }
        }
    }

    // MARK: - AI 解读（手动触发 + 缓存，A 组 2026-11-30）
    //
    // - 没点“AI 解读”就不跑：onAppear 只读缓存，不发任何请求。
    // - 点后按设置里启用的引擎选一条（两条都可关）；只有一条启用时
    //   直接跑，不再多问一次；两条都关时退回上方的抽取式摘要，不编内容。
    // - 结果按论文 id + 引擎缓存：重复点开直接显示缓存，不重复调用。
    // - “重新解读”清掉该引擎的缓存再跑一次（手动，仍不自动）。
    private var aiInterpretationSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("AI 解读").font(.headline)
            if isLoadingInterpretation {
                ProgressView("正在解读…").font(.caption)
            } else if let interpretation = aiInterpretation {
                if let engine = aiInterpretationEngine {
                    Text("引擎：\(engine.displayName) · 依据：\(interpretation.basis == "full_text" ? "全文" : "摘要")")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                interpretationFieldRow(label: "研究问题", field: interpretation.researchQuestion)
                interpretationFieldRow(label: "逻辑链", field: interpretation.logicChain)
                interpretationFieldRow(label: "方法深讲", field: interpretation.methodDeepDive)
                interpretationFieldRow(label: "验证方法", field: interpretation.validationMethods)
                interpretationFieldRow(label: "局限", field: interpretation.limitations)
                interpretationFieldRow(label: "可借鉴点", field: interpretation.reusablePoints)
                Text("未拿到全文的字段写“未核实”，不编内容；每条带原文依据。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Button("重新解读") {
                    forceRefreshInterpretation = true
                    isShowingEnginePicker = true
                }
                    .buttonStyle(.bordered)
            } else if let interpretationError {
                Text(interpretationError).font(.caption).foregroundStyle(.secondary)
                Button("重试") { isShowingEnginePicker = true }
                    .buttonStyle(.bordered)
            }
            if aiInterpretation == nil && !isLoadingInterpretation && interpretationError == nil {
                if AIConfigStore.load().enabledEngines.isEmpty {
                    Text("未启用任何 AI 引擎：上方抽取式摘要仍可用。在设置 → AI 解读里开启一条引擎后可手动解读。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Button("AI 解读") { requestInterpretation() }
                        .buttonStyle(.borderedProminent)
                }
            }
        }
    }

    @ViewBuilder
    private func interpretationFieldRow(label: String, field: AIInterpretationField) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label).font(.subheadline.weight(.semibold))
            Text(field.text).font(.body)
            ForEach(field.quotes, id: \.self) { quote in
                Text("“\(quote)”").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    /// 只读缓存，不发请求：onAppear 时调用，所以点开即有旧解读也不花钱。
    private func loadCachedInterpretation() {
        let config = AIConfigStore.load()
        let engines = [config.defaultEngine] + config.enabledEngines
        for engine in engines {
            if let cached = AIInterpretationCache.load(paperID: paper.id, engine: engine) {
                aiInterpretation = cached
                aiInterpretationEngine = engine
                return
            }
        }
    }

    private func requestInterpretation() {
        let engines = AIConfigStore.load().enabledEngines
        if engines.isEmpty { return } // 文案已在 section 里说明，退回抽取式摘要
        if engines.count == 1 {
            Task { await runInterpretation(engine: engines[0]) }
        } else {
            isShowingEnginePicker = true
        }
    }

    private func runInterpretation(engine: AIEngine) async {
        if forceRefreshInterpretation {
            AIInterpretationCache.clear(paperID: paper.id, engine: engine)
            forceRefreshInterpretation = false
        }
        // 缓存命中直接显示，不调用（“重新解读”会先清缓存再调这里）。
        if let cached = AIInterpretationCache.load(paperID: paper.id, engine: engine) {
            aiInterpretation = cached
            aiInterpretationEngine = engine
            interpretationError = nil
            return
        }
        isLoadingInterpretation = true
        interpretationError = nil
        defer { isLoadingInterpretation = false }
        do {
            let client = AIClient()
            let result = try await client.interpret(
                paper: paper, engine: engine,
                backendBaseURL: appState.backendBaseURL)
            AIInterpretationCache.save(result)
            aiInterpretation = result
            aiInterpretationEngine = engine
        } catch {
            interpretationError = (error as? LocalizedError)?.errorDescription
                ?? "解读失败：\(error.localizedDescription)"
        }
    }

    private func loadSummary() async {
        guard !appState.backendBaseURL.isEmpty else {
            summaryError = "摘要暂不可用"
            return
        }
        let client = APIClient(baseURLString: appState.backendBaseURL)
        guard client.isConfigured else {
            summaryError = "摘要暂不可用"
            return
        }
        isLoadingSummary = true
        defer { isLoadingSummary = false }
        do {
            if let summary = try await client.fetchPaperSummary(id: paper.id),
               summary.hasAbstract, !summary.isEmpty {
                paperSummary = summary
            } else {
                summaryError = "摘要暂不可用"
            }
        } catch {
            summaryError = "摘要暂不可用"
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
            if articleURL != nil {
                Button {
                    safariURL = articleURL
                    isShowingSafari = true
                } label: {
                    Label("打开原文", systemImage: "safari")
                }
                .buttonStyle(.bordered)
                if let articleURL {
                    // Secondary option: leave the app for the system browser.
                    Link("在 Safari 中打开", destination: articleURL)
                        .font(.caption)
                }
            } else {
                Text("无原文链接。付费论文请通过机构权限或 OA 入口访问，本应用不绕过付费墙。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if let articleURL {
                // Share the article itself (title + original link), not
                // just a citation export.
                ShareLink("分享文章", item: articleURL, subject: Text(paper.title), message: Text(paper.title))
            }
            if localPDFURL != nil {
                Button("删除已下载的 PDF", role: .destructive) {
                    deleteDownloadedPDF()
                }
                .buttonStyle(.bordered)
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

    /// Deletes the downloaded PDF file and drops the paper from the
    /// in-memory download index, so the Library offline list (which
    /// rebuilds itself by scanning Documents on launch) no longer lists it.
    private func deleteDownloadedPDF() {
        let fileName = Deduplication.normalisedTitle(paper.title) + ".pdf"
        if let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first {
            try? FileManager.default.removeItem(at: documents.appendingPathComponent(fileName))
        }
        appState.downloadedPaperIDs.remove(paper.id)
        downloadMessage = "已删除下载的 PDF。"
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

    private func triggerTranslation() {
        if translationConfig == nil {
            translationConfig = TranslationSession.Configuration(
                source: Locale.Language(identifier: "en"),
                target: Locale.Language(identifier: "zh-Hans")
            )
        } else {
            translationConfig?.invalidate()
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

// MARK: - In-app browser (SFSafariViewController, minimal wrapper)
//
// "打开原文" opens here by default so the reader never leaves the app;
// "在 Safari 中打开" in the actions section is the opt-out that hands
// the same URL to the system browser.

private struct SafariView: UIViewControllerRepresentable {
    var url: URL

    func makeUIViewController(context: Context) -> SFSafariViewController {
        SFSafariViewController(url: url)
    }

    func updateUIViewController(_ uiViewController: SFSafariViewController, context: Context) {}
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
