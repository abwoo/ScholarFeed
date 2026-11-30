import SwiftUI
import SwiftData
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
///
/// 真机反馈轮（2026-11-30）修掉的四项，根因见各处注释：
/// 1. 一直转：摘要加载无超时、无失败态、无重试；`.task` 无 id，
///    每次视图重建都可能重跑。现摘要/AI/PDF/下载各管各的加载态，
///    摘要 20 秒超时 + 失败中文原因 + 重试按钮，`.task(id: paper.id)`
///    每篇文章只触发一次。
/// 2. 标题/摘要没封装：标题区、元信息区、摘要区拆进
///    ReaderComponents.swift（PaperHeaderView / PaperMetaView /
///    AbstractView），缺字段有兜底（“作者未知”“日期未知”“暂无摘要”），
///    长文本换行不截断、支持选中。
/// 3. ••• 菜单没反应：原来根本没有 ••• 菜单，三个操作是正文下方
///    的内联按钮，且各有静默失败路径（下载无 PDF 时直接 return、
///    PDF 的 sheet 在 URL 为空时是空白页、Safari 的 sheet 同理）。
///    现工具栏有真的 ••• 菜单，每个操作先校验、再执行，
///    不可用时弹中文原因；下载有进度、完成/失败都有提示。
/// 4. 高亮与笔记乱：原来摘录只能手打（正文不可选中）、笔记只能
///    建不能改不能删、保存 `try?` 静默吞错；`PaperNote` 模型存在
///    但无任何 UI 与 Store 引用，整篇笔记根本不存在。现拆成
///    HighlightRowView / HighlightEditorView / PaperNoteEditorView，
///    摘录与笔记分开展示、可编辑、可删除，全部走 SwiftData
///    （StoredHighlight / StoredPaperNote），保存失败会报错。
///    选中即高亮轮（2026-11-30）：摘要改走 UITextView 桥接
///    （HighlightTextView.swift），长按选中、点菜单里的“高亮”就
///    直接存（paperID + 选中文本 + 偏移量），文本里即时变黄；点
///    已有高亮可看摘录、写笔记、删除。复制粘贴编辑器留作备用。
struct ReaderView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext
    @Environment(\.dismiss) private var dismiss
    @Query(sort: [SortDescriptor(\StoredHighlight.createdAt, order: .forward)])
    private var storedHighlights: [StoredHighlight]
    @Query private var storedNotes: [StoredPaperNote]

    var paper: Paper

    @State private var isShowingPDF = false
    @State private var pdfURLToShow: URL?
    @State private var isDownloading = false
    @State private var noticeMessage: String?
    @State private var isAddingHighlight = false
    @State private var editingHighlight: Highlight?
    @State private var highlightPendingDelete: Highlight?
    /// Select-to-highlight double-tap guard: the @Query list refreshes
    /// after the first insert, so a second tap within 300ms would
    /// otherwise insert the same range+text twice.
    @State private var lastHighlightSaveKey = ""
    @State private var lastHighlightSaveAt = Date.distantPast
    @State private var noteText = ""
    @State private var noteSaveMessage: String?
    @State private var notePendingDelete = false
    @State private var isConfirmingDeletePDF = false
    @State private var translatedAbstract: String?
    @State private var translationError: String?
    @State private var isTranslating = false
    @State private var translationConfig: TranslationSession.Configuration?
    @State private var summaryState: SummaryState = .idle
    // AI 解读（2026-11-30，A 组）：只手动触发。点“AI 解读”才跑，没点
    // 不跑、不自动、不后台跑；结果按论文 id + 引擎缓存进 UserDefaults，
    // 重复点开直接读缓存，不重复调用、不重复花钱。
    @State private var aiInterpretation: AIInterpretation?
    @State private var aiInterpretationEngine: AIEngine?
    @State private var isLoadingInterpretation = false
    @State private var interpretationError: String?
    // 上次解读失败是不是设备端不可用（2026-11-30 细节轮追加）：
    // 是，才在报错区给“改用通用 API 模型解读 / 去设置里配”兜底按钮；
    // 其它失败（超时、Key 无效、限流……）不给，避免把无关失败引向换引擎。
    @State private var interpretationFailedOnDevice = false
    @State private var isShowingEnginePicker = false
    @State private var forceRefreshInterpretation = false
    @State private var isShowingSafari = false
    @State private var safariURL: URL?
    // 全文/问答/图表区（2026-11-30，Reader 第一档）：三个区各自持有
    // 自己的加载态，见 ReaderFullText.swift / ReaderQA.swift /
    // ReaderFigures.swift。这里只留一个跳转到插件页的状态（全文
    // 缺失且 Exa 未接 Key 时用）。
    @State private var isShowingPlugins = false
    @State private var isShowingObsidianExport = false
    // 稍后读 + 阅读进度（2026-11-30，第三档 C 组）：队列走 SwiftData
    //（StoredReadLater，与收藏互不干扰）；进度只存本地 UserDefaults。
    @State private var isInReadLater = false
    @State private var isTogglingReadLater = false
    @State private var readingProgressValue: Double = 0

    /// 摘要加载分开的状态机：正文、摘要、AI 解读各管各的，
    /// 一个卡住不拖垮整页。
    private enum SummaryState {
        case idle
        case loading
        case loaded(PaperSummary)
        case failed(String)
    }

    /// The article itself (not an export): DOI first, else the PDF / feed
    /// link. Nil when the paper has neither — nothing is invented.
    /// DOI 按段编码（`DOIURL`）：`?` / `#` 也编码，含这些字符的
    /// DOI 原先会在 `?` / `#` 处被截断；编码失败才静默跌回 pdfUrl。
    private var articleURL: URL? {
        if let doi = paper.doi, !doi.isEmpty, let url = DOIURL.url(for: doi) {
            return url
        }
        return paper.pdfUrl
    }

    private var highlights: [Highlight] {
        storedHighlights.filter { $0.paperID == paper.id }.map { $0.toHighlight() }
    }

    private var paperNote: StoredPaperNote? {
        storedNotes.first { $0.paperID == paper.id }
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    PaperHeaderView(paper: paper)
                        .id(ReadingProgressAnchor.top.rawValue)
                        .onAppear { recordReadingProgress(ReadingProgressAnchor.top.progress) }
                    // 预计时间 + 进度条（2026-11-30，第三档 C 组）：
                    // 摘要 + 已缓存全文拼起来估算，文案写“约 N 分钟”。
                    ReadingProgressHeaderView(
                        paperID: paper.id,
                        text: readingEstimateText,
                        progress: readingProgressValue
                    )
                    AbstractView(
                        abstract: paper.abstract,
                        translatedAbstract: translatedAbstract,
                        translationError: translationError,
                        isTranslating: isTranslating,
                        onTranslate: { triggerTranslation() },
                        highlights: highlights,
                        onHighlightSelected: { range, text in
                            saveHighlightFromSelection(range: range, text: text)
                        },
                        onTapHighlight: { highlight in editingHighlight = highlight }
                    )
                    .id(ReadingProgressAnchor.quarter.rawValue)
                    .onAppear { recordReadingProgress(ReadingProgressAnchor.quarter.progress) }
                    // 全文区：摘要下面、AI 解读上面（2026-11-30，Reader
                    // 第一档）。自带加载态与缓存，见 ReaderFullText.swift；
                    // 高亮桥接复用摘要的 HighlightableAbstractView。
                    FullTextSection(
                        paper: paper,
                        backendBaseURL: appState.backendBaseURL,
                        highlights: highlights,
                        onHighlightSelected: { range, text in
                            saveHighlightFromSelection(range: range, text: text)
                        },
                        onTapHighlight: { highlight in editingHighlight = highlight },
                        onShowPlugins: { isShowingPlugins = true }
                    )
                    .id(ReadingProgressAnchor.half.rawValue)
                    .onAppear { recordReadingProgress(ReadingProgressAnchor.half.progress) }
                    PaperMetaView(paper: paper)
                    aiSummarySection
                    aiInterpretationSection
                    PaperQASection(paper: paper, backendBaseURL: appState.backendBaseURL)
                    FiguresSection(paper: paper, backendBaseURL: appState.backendBaseURL)
                    PaperCitationsSection(paper: paper, backendBaseURL: appState.backendBaseURL)
                    actionsSection
                    highlightsSection
                        .id(ReadingProgressAnchor.threeQuarters.rawValue)
                        .onAppear { recordReadingProgress(ReadingProgressAnchor.threeQuarters.progress) }
                    PaperNoteEditorView(
                        noteText: $noteText,
                        hasSavedNote: paperNote != nil,
                        saveMessage: noteSaveMessage,
                        onSave: { savePaperNote() },
                        onDelete: { notePendingDelete = true }
                    )
                    .id(ReadingProgressAnchor.bottom.rawValue)
                    .onAppear { recordReadingProgress(ReadingProgressAnchor.bottom.progress) }
                }
                .padding()
            }
            .scrollDismissesKeyboard(.interactively)
            .onAppear {
                restoreReadingPosition(proxy: proxy)
            }
            }
            .navigationTitle("阅读")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { appState.toggleSaved(paper) } label: {
                        Label(appState.isSaved(paper) ? "取消收藏" : "收藏",
                              systemImage: appState.isSaved(paper) ? "bookmark.fill" : "bookmark")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    // 稍后读（2026-11-30，第三档 C 组）：只写队列，
                    // 不碰收藏状态——进队列不自动收藏，收藏也不进队列。
                    Button { toggleReadLater() } label: {
                        Label(isInReadLater ? "已在稍后读" : "稍后读",
                              systemImage: isInReadLater ? "clock.fill" : "clock")
                    }
                    .disabled(isTogglingReadLater)
                }
                ToolbarItem(placement: .topBarTrailing) {
                    // 真正的 ••• 菜单：离线下载 / 阅读 PDF / 打开原文
                    // 原先不存在，用户在页里找不到入口；三个操作也
                    // 各有静默失败路径，现每个都先校验再执行。
                    Menu {
                        Button {
                            requestDownload()
                        } label: {
                            Label(localPDFURL == nil ? "离线下载" : "已下载，可离线阅读", systemImage: "arrow.down.circle")
                        }
                        .disabled(isDownloading)
                        Button {
                            requestOpenPDF()
                        } label: {
                            Label("阅读 PDF", systemImage: "doc.richtext")
                        }
                        Button {
                            requestOpenOriginal()
                        } label: {
                            Label("打开原文", systemImage: "safari")
                        }
                        Button {
                            isShowingObsidianExport = true
                        } label: {
                            Label("导出到 Obsidian", systemImage: "square.and.arrow.up")
                        }
                        if localPDFURL != nil {
                            Button("删除已下载的 PDF", role: .destructive) {
                                isConfirmingDeletePDF = true
                            }
                        }
                    } label: {
                        Label("更多操作", systemImage: "ellipsis.circle")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
            .sheet(isPresented: $isShowingPDF) {
                if let pdfURLToShow {
                    PDFReaderSheet(url: pdfURLToShow, title: paper.title)
                } else {
                    // 防御：正常流程下 requestOpenPDF 已校验，不会走到
                    // 这里；但 sheet 再也不许是空白页。
                    Text("没有可打开的 PDF。")
                }
            }
            .sheet(isPresented: $isShowingSafari) {
                if let safariURL {
                    SafariView(url: safariURL)
                        .ignoresSafeArea()
                } else {
                    Text("原文链接无效，无法打开。")
                }
            }
            .sheet(isPresented: $isShowingObsidianExport) {
                ObsidianExportSheet(
                    paper: paper,
                    highlights: highlights,
                    paperNote: paperNote?.toPaperNote(),
                    interpretation: aiInterpretation)
            }
            .sheet(isPresented: $isAddingHighlight) {
                HighlightEditorView(initialText: "", initialNote: "") { text, note in
                    saveHighlight(text: text, note: note)
                } onCancel: {
                    isAddingHighlight = false
                }
            }
            .sheet(item: $editingHighlight) { highlight in
                HighlightEditorView(initialText: highlight.text, initialNote: highlight.note ?? "") { text, note in
                    updateHighlight(highlight, text: text, note: note)
                } onCancel: {
                    editingHighlight = nil
                }
            }
            .alert("提示", isPresented: Binding(get: { noticeMessage != nil }, set: { if !$0 { noticeMessage = nil } })) {
                Button("好", role: .cancel) { noticeMessage = nil }
            } message: {
                Text(noticeMessage ?? "")
            }
            .confirmationDialog("删除这条高亮？", isPresented: Binding(get: { highlightPendingDelete != nil }, set: { if !$0 { highlightPendingDelete = nil } })) {
                Button("删除", role: .destructive) {
                    if let highlight = highlightPendingDelete { deleteHighlight(highlight) }
                    highlightPendingDelete = nil
                }
                Button("取消", role: .cancel) { highlightPendingDelete = nil }
            }
            .confirmationDialog("删除已下载的 PDF？", isPresented: $isConfirmingDeletePDF) {
                Button("删除", role: .destructive) { deleteDownloadedPDF() }
                Button("取消", role: .cancel) {}
            } message: {
                Text("只删除本机下载的 PDF 文件，论文本身与收藏不受影响。")
            }
            .confirmationDialog("删除整篇笔记？", isPresented: $notePendingDelete) {
                Button("删除", role: .destructive) { deletePaperNote() }
                Button("取消", role: .cancel) {}
            } message: {
                Text("删除后无法恢复。")
            }
            .onAppear {
                appState.recordRead(paper)
                loadCachedInterpretation()
                if let saved = paperNote?.body { noteText = saved }
                isInReadLater = Store.isInReadLater(paperID: paper.id, in: modelContext)
                readingProgressValue = ReadingProgress.progress(paperID: paper.id)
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
            .task(id: paper.id) { await loadSummary() }
            // 全文缺失且 Exa 未接 Key 时的“去插件页接 Key”跳转。
            .navigationDestination(isPresented: $isShowingPlugins) { PluginListView() }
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
                        translationError = "翻译失败：\(error.userFacingMessage)。可选中摘要后使用系统翻译。"
                        isTranslating = false
                    }
                }
            }
        }
    }

    // MARK: - Sections

    // Extractive summary from GET /api/v1/papers/{id}/summary (B group,
    // 2026-11-30): abstract-only, sentences copied from the abstract, no
    // external LLM, nothing invented. Any failure -- backend unconfigured,
    // paper not found (404), no abstract -- shows "摘要暂不可用" and
    // nothing else. The basis picker is gone on purpose: the endpoint is
    // abstract-only, so offering "基于全文" would be a lie.
    //
    // 真机反馈轮：加载态独立（`summaryState`），20 秒超时，失败给
    // 中文原因 + 重试按钮，不再无限转圈。
    private var aiSummarySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("要点摘要").font(.headline)
            AISummaryProvenanceLabel()
            switch summaryState {
            case .idle:
                Text("摘要尚未加载。").font(.caption).foregroundStyle(.secondary)
            case .loading:
                ProgressView("正在生成摘要…")
                    .font(.caption)
            case .loaded(let summary):
                summaryRow(label: "研究问题", text: summary.researchQuestion)
                summaryRow(label: "方法", text: summary.method)
                summaryRow(label: "结果", text: summary.result)
                summaryRow(label: "局限", text: summary.limitations)
            case .failed(let reason):
                Text(reason).font(.caption).foregroundStyle(.secondary)
                Button("重试") { Task { await loadSummary() } }
                    .buttonStyle(.bordered)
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
                interpretationFieldRow(label: "方法解读", field: interpretation.methodDeepDive)
                interpretationFieldRow(label: "验证方法", field: interpretation.validationMethods)
                interpretationFieldRow(label: "局限", field: interpretation.limitations)
                interpretationFieldRow(label: "可借鉴点", field: interpretation.reusablePoints)
                Button("重新解读") {
                    forceRefreshInterpretation = true
                    isShowingEnginePicker = true
                }
                    .buttonStyle(.bordered)
            } else if let interpretationError {
                Text(interpretationError).font(.caption).foregroundStyle(.secondary)
                // 设备端失败兜底（2026-11-30 细节轮追加）：只在上次失败是
                // 设备端不可用时出现。API 配齐（直连或后端）时点一下直接
                // 用 API 引擎跑本次解读——只在用户点下的那一下才换引擎，
                // 不自动换、不改默认引擎；没配齐时按钮进 AI 设置页去配。
                // 报错文案本身已由 runInterpretation 的 catch 从
                // AIClientError.onDeviceUnavailable 透传具体原因
                // （OnDeviceUnavailableReason.message），这里不再复述。
                if let fallbackAction = onDeviceFallbackAction {
                    if fallbackAction == .runAPI {
                        Button(OnDeviceFallback.buttonTitle(for: fallbackAction)) {
                            Task { await runInterpretation(engine: .api) }
                        }
                        .buttonStyle(.bordered)
                    } else {
                        NavigationLink(OnDeviceFallback.buttonTitle(for: fallbackAction)) {
                            AISettingsView()
                        }
                        .buttonStyle(.bordered)
                    }
                }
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

    /// 设备端失败后的兜底动作（nil = 不给兜底）：只在最近一次失败是设备端
    /// 不可用时出现；API 引擎在设置里被关掉时也不出现（用户主动关的，
    /// 不替他开）。“API 配齐”指直连三项齐全，或后端已配（API 引擎可走后端 Key）。
    private var onDeviceFallbackAction: OnDeviceFallback.Action? {
        guard interpretationFailedOnDevice else { return nil }
        let config = AIConfigStore.load()
        return OnDeviceFallback.action(
            apiEnabled: config.apiEnabled,
            apiConfigured: config.isAPIConfigured,
            backendConfigured: !appState.backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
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
        // Double-tap guard: the button is hidden while loading, but the
        // engine picker can still fire a second run — ignore it.
        guard !isLoadingInterpretation else { return }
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
        interpretationFailedOnDevice = false
        defer { isLoadingInterpretation = false }
        do {
            let client = AIClient()
            // 60 秒超时（与摘要/全文/问答同款）：设备端调用此前
            // 没有任何超时，模型卡住时整页一直转。超时给中文原因，
            // 错误区自带“重试”按钮。
            // `withTimeout` 的 operation 是 @Sendable 闭包：`appState`
            //（非 Sendable 的 @Observable 类）不能被它捕获。先在主线程上
            // 把地址取出来，只把 Sendable 的字符串传进去。
            let backendBaseURL = appState.backendBaseURL
            let result = try await withTimeout(seconds: 60) {
                try await client.interpret(
                    paper: paper, engine: engine,
                    backendBaseURL: backendBaseURL)
            }
            AIInterpretationCache.save(result)
            aiInterpretation = result
            aiInterpretationEngine = engine
        } catch {
            // 错误透传（2026-11-30 细节轮已核实接通，无需再改）：
            // `withTimeout` 原样重抛子任务的错误，所以设备端抛出的
            // `AIClientError.onDeviceUnavailable` 到这里仍是原类型，
            // errorDescription 里已带具体原因（见 OnDeviceAvailability）。
            // 这里只多记一个布尔值，供报错区的兜底按钮判断用。
            if let clientError = error as? AIClientError,
               case .onDeviceUnavailable = clientError {
                interpretationFailedOnDevice = true
            }
            interpretationError = (error as? LocalizedError)?.errorDescription
                ?? "解读失败：\(error.userFacingMessage)"
        }
    }

    /// 摘要加载：20 秒超时，失败给中文原因 + 重试入口。
    /// 未配置后端时直接失败态（不是无限转圈）；`.task(id: paper.id)`
    /// 保证每篇文章只触发一次，视图重建不重跑。
    private func loadSummary() async {
        guard !appState.backendBaseURL.isEmpty else {
            summaryState = .failed("摘要暂不可用：未配置后端。可在设置里填写后端地址，或直接阅读上方摘要。")
            return
        }
        let client = APIClient(baseURLString: appState.backendBaseURL)
        guard client.isConfigured else {
            summaryState = .failed("摘要暂不可用：后端地址无效，请在设置里检查。")
            return
        }
        summaryState = .loading
        do {
            let summary = try await withTimeout(seconds: 20) {
                try await client.fetchPaperSummary(id: paper.id)
            }
            if let summary, summary.hasAbstract, !summary.isEmpty {
                summaryState = .loaded(summary)
            } else {
                summaryState = .failed("摘要暂不可用：这篇论文没有摘要可供抽取。")
            }
        } catch {
            summaryState = .failed("摘要加载失败：\(error.userFacingMessage)")
        }
    }

    private var actionsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("操作").font(.headline)
            if isDownloading {
                ProgressView("正在下载 PDF…")
                    .font(.caption)
            } else if paper.pdfUrl == nil {
                Text("这篇论文没有提供 PDF。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if articleURL != nil {
                if let articleURL {
                    // Secondary option: leave the app for the system browser.
                    Link("在 Safari 中打开", destination: articleURL)
                        .font(.caption)
                }
            } else {
                Text("无原文链接。")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if let articleURL {
                // Share the article itself (title + original link), not
                // just a citation export.
                ShareLink("分享文章", item: articleURL, subject: Text(paper.title), message: Text(paper.title))
            }
            HStack(spacing: 12) {
                ShareLink("导出 BibTeX", item: bibTeX(for: paper))
                ShareLink("导出 RIS", item: ris(for: paper))
            }
            Link("在 Zotero 官网查看导入说明", destination: URL(string: "https://www.zotero.org/")!)
                .font(.caption)
        }
    }

    private var highlightsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("高亮与笔记").font(.headline)
                Spacer()
                Button("添加") { isAddingHighlight = true }
            }
            if highlights.isEmpty {
                Text("暂无高亮。长按选中摘要里的文字，点“高亮”即可保存。")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ForEach(highlights) { highlight in
                HighlightRowView(
                    highlight: highlight,
                    onEdit: { editingHighlight = highlight },
                    onDelete: { highlightPendingDelete = highlight }
                )
            }
        }
    }

    // MARK: - Actions（••• 菜单入口：先校验，再执行，不可用就明说）

    private var localPDFURL: URL? {
        let fileName = Deduplication.normalisedTitle(paper.title) + ".pdf"
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first?
            .appendingPathComponent(fileName)
        guard let url, FileManager.default.fileExists(atPath: url.path) else { return nil }
        return url
    }

    /// 离线下载：无 PDF 时直接给中文原因（原先 `guard` 失败就
    /// `return`，看起来像点了没反应）；下载 60 秒超时，慢时有
    /// “正在下载 PDF…”进度，成功/失败都弹提示。
    private func requestDownload() {
        guard let remote = paper.pdfUrl else {
            noticeMessage = "这篇论文没有提供 PDF，无法离线下载。"
            return
        }
        if localPDFURL != nil {
            noticeMessage = "已经下载过了，可离线阅读。"
            return
        }
        Task { await downloadPDF(from: remote) }
    }

    private func downloadPDF(from remote: URL) async {
        isDownloading = true
        defer { isDownloading = false }
        do {
            let tempURL = try await withTimeout(seconds: 60) {
                let (temp, _) = try await URLSession.shared.download(from: remote)
                return temp
            }
            let fileName = Deduplication.normalisedTitle(paper.title) + ".pdf"
            guard let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first else {
                noticeMessage = "下载失败：找不到本地文档目录，请稍后重试。"
                return
            }
            let destination = documents.appendingPathComponent(fileName)
            if FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.removeItem(at: destination)
            }
            try FileManager.default.moveItem(at: tempURL, to: destination)
            appState.downloadedPaperIDs.insert(paper.id)
            noticeMessage = "已下载，可离线阅读。"
        } catch {
            noticeMessage = "下载失败：\(error.userFacingMessage)"
        }
    }

    /// 阅读 PDF：无 PDF 时给中文原因；有 PDF 才 present sheet，
    /// 且 sheet 一定带 URL（原先 URL 为空时 sheet 是空白页）。
    private func requestOpenPDF() {
        guard let pdfURL = localPDFURL ?? paper.pdfUrl else {
            noticeMessage = "这篇论文没有提供 PDF。"
            return
        }
        pdfURLToShow = pdfURL
        isShowingPDF = true
    }

    /// 打开原文：URL 为空或 scheme 非 http(s) 时给中文原因
    /// （原先静默失败）；有效时用应用内 SafariView 打开。
    private func requestOpenOriginal() {
        guard let url = articleURL else {
            noticeMessage = "这篇论文没有原文链接。"
            return
        }
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else {
            noticeMessage = "原文链接无效，无法打开。"
            return
        }
        safariURL = url
        isShowingSafari = true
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
        noticeMessage = "已删除下载的 PDF。"
    }

    // MARK: - Highlights & notes（全部走 SwiftData，保存失败会报错）

    /// Select-to-highlight (UITextView bridge): the bridge hands back the
    /// UTF-16 range the user selected plus the text itself. The range is
    /// stored so the yellow background lands on exactly the selected
    /// words (and survives relaunch); the text is stored too, so a
    /// highlight still resolves when the range no longer matches. An
    /// identical highlight on the same range is not stacked twice.
    private func saveHighlightFromSelection(range: NSRange, text: String) {
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        // Same range+text twice within 300ms is one tap, not two
        // highlights: the @Query list has not refreshed yet after the
        // first insert, so the stored-highlights check below cannot
        // see it. The local key catches the repeat.
        let saveKey = "\(range.location)-\(range.length)-\(text)"
        let now = Date()
        if saveKey == lastHighlightSaveKey, now.timeIntervalSince(lastHighlightSaveAt) < 0.3 {
            return
        }
        lastHighlightSaveKey = saveKey
        lastHighlightSaveAt = now
        if highlights.contains(where: { $0.text == text && $0.rangeLocation == range.location && $0.rangeLength == range.length }) { return }
        let highlight = Highlight(paperID: paper.id, text: text,
                                  rangeLocation: range.location, rangeLength: range.length)
        modelContext.insert(StoredHighlight(highlight: highlight))
        do {
            try modelContext.save()
        } catch {
            noticeMessage = "高亮保存失败：\(error.userFacingMessage)，请重试。"
        }
    }

    private func saveHighlight(text: String, note: String?) {
        let highlight = Highlight(paperID: paper.id, text: text, note: note)
        modelContext.insert(StoredHighlight(highlight: highlight))
        do {
            try modelContext.save()
            isAddingHighlight = false
        } catch {
            noticeMessage = "高亮保存失败：\(error.userFacingMessage)，请重试。"
        }
    }

    private func updateHighlight(_ highlight: Highlight, text: String, note: String?) {
        switch Store.updateHighlight(id: highlight.id, text: text, note: note, in: modelContext) {
        case .success:
            editingHighlight = nil
        case .failure(let error):
            noticeMessage = "高亮更新失败：\(error.errorDescription ?? error.userFacingMessage)"
        }
    }

    private func deleteHighlight(_ highlight: Highlight) {
        if case .failure(let error) = Store.deleteHighlight(id: highlight.id, in: modelContext) {
            noticeMessage = "高亮删除失败：\(error.errorDescription ?? error.userFacingMessage)"
        }
    }

    private func savePaperNote() {
        let body = noteText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !body.isEmpty else {
            noteSaveMessage = "笔记为空，无需保存。"
            return
        }
        switch Store.savePaperNote(PaperNote(paperID: paper.id, body: body), in: modelContext) {
        case .success:
            noteSaveMessage = "笔记已保存，重启后还在。"
        case .failure(let error):
            noteSaveMessage = "笔记保存失败：\(error.errorDescription ?? error.userFacingMessage)"
        }
    }

    private func deletePaperNote() {
        switch Store.deletePaperNote(paperID: paper.id, in: modelContext) {
        case .success:
            noteText = ""
            noteSaveMessage = "笔记已删除。"
        case .failure(let error):
            noteSaveMessage = "笔记删除失败：\(error.errorDescription ?? error.userFacingMessage)"
        }
    }

    // MARK: - 稍后读 + 阅读进度（2026-11-30，第三档 C 组）

    /// 预计时间的文本来源：摘要 + 已缓存的全文（全文还没加载时
    /// 只有摘要，估算只按摘要算；文案里的“约”字已写明这是估算，不是准确数字）。
    private var readingEstimateText: String {
        var parts: [String] = []
        if let abstract = paper.abstract, !abstract.isEmpty { parts.append(abstract) }
        if let fullText = FullTextCache.load(paperID: paper.id)?.text,
           !fullText.isEmpty { parts.append(fullText) }
        return parts.joined(separator: "\n")
    }

    /// 工具栏“稍后读”开关：只写 `StoredReadLater` 队列，不碰
    /// 收藏状态。来源记 `.today` 是兜底：Reader 不知道自己是
    /// 从 Today 还是 Library 打开的；Today / Library 的行加入
    /// 时传真实来源（见 ReadLaterView 与汇报里的接入代码）。
    private func toggleReadLater() {
        guard !isTogglingReadLater else { return }
        isTogglingReadLater = true
        defer { isTogglingReadLater = false }
        if isInReadLater {
            switch Store.removeFromReadLater(paperID: paper.id, in: modelContext) {
            case .success:
                isInReadLater = false
            case .failure(let error):
                noticeMessage = "移出稍后读失败：\(error.errorDescription ?? error.userFacingMessage)"
            }
        } else {
            switch Store.addToReadLater(paper, source: .today, in: modelContext) {
            case .success:
                isInReadLater = true
            case .failure(let error):
                noticeMessage = "加入稍后读失败：\(error.errorDescription ?? error.userFacingMessage)"
            }
        }
    }

    /// 记录一个进度里程碑。进度只增不减（往回滚时锚点重现不把
    /// 进度写回去），每次写本地 UserDefaults；进度 ≥ 0.95 时
    /// 标已读（`recordRead` 本身有“只减一次未读”的 guard，
    /// 重复调用无害）。
    private func recordReadingProgress(_ progress: Double) {
        let next = max(readingProgressValue, ReadingProgress.clamped(progress))
        let changed = next != readingProgressValue
        readingProgressValue = next
        if changed || next >= ReadingProgress.finishedThreshold {
            ReadingProgress.save(paperID: paper.id, progress: next)
        }
        if next >= ReadingProgress.finishedThreshold {
            appState.recordRead(paper)
        }
    }

    /// 打开时滚回上次进度对应的锚点（不是精确到行的位置，见
    /// `ReadingProgressAnchor` 的注释）。进度 ≤ 0.05 时不滚，
    /// 留在顶部；`async` 等首屏布局完成后再滚。
    private func restoreReadingPosition(proxy: ScrollViewProxy) {
        let saved = ReadingProgress.progress(paperID: paper.id)
        readingProgressValue = saved
        guard saved > 0.05 else { return }
        let anchor = ReadingProgressAnchor.anchor(for: saved)
        DispatchQueue.main.async {
            proxy.scrollTo(anchor.rawValue, anchor: .top)
        }
    }

    private func triggerTranslation() {
        if translationConfig == nil {
            translationConfig = TranslationSession.Configuration(
                source: Locale.Language(identifier: "en"),
                target: Locale.Language(identifier: "zh-Hans")
            )
        } else {
            translationConfig?.invalidate()
            // Clear the config so the next tap builds a fresh session:
            // invalidating alone leaves a dead config that can never
            // start a new translation.
            translationConfig = nil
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
