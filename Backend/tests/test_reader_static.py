"""Reader 真机反馈轮回归（2026-11-30）：Swift 静态检查。

本机无 Xcode，iOS 改动只做静态检查（括号平衡 + 引用存在 +
行为断言），见各测试 docstring；真机复核仍待用户做。

覆盖本轮修掉的四项：
1. 加载一直转：摘要 20 秒超时、失败态 + 重试按钮、`.task(id:)`
   每篇只触发一次、PDF 不再主线程同步 `PDFDocument(url:)`。
2. 标题/摘要没封装：标题区/元信息区/摘要区拆成独立组件，
   缺字段兜底（作者未知/日期未知/暂无摘要/标题未知）。
3. ••• 菜单没反应：工具栏有真的 `ellipsis.circle` 菜单；
   下载/PDF/打开原文先校验再执行，不可用时给中文原因。
4. 高亮与笔记乱：摘录/笔记拆成独立编辑器组件，可编辑可删除；
   整篇笔记补 `StoredPaperNote` + Store 方法 + 注册进 schema；
   保存失败不再 `try?` 静默吞错。
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "iOS"

READER = IOS / "Features/Reader/ReaderView.swift"
COMPONENTS = IOS / "Features/Reader/ReaderComponents.swift"
USER_FACING_ERRORS = IOS / "Core/UserFacingErrors.swift"
STORE = IOS / "Persistence/Store.swift"
APP = IOS / "App/ScholarFeedApp.swift"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_comments(src: str) -> str:
    """Strip // and /* */ comments without touching string literals.

    A naive regex would eat `//` inside URL strings (e.g.
    `"https://doi.org/..."`) and break the balance count, so this scans
    character by character and skips string contents whole — including
    backslash-paren interpolations, which are balanced by construction.
    """
    out = []
    i, n = 0, len(src)
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j == -1 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif src[i] == '"':
            if src.startswith('"""', i):
                j = src.find('"""', i + 3)
                i = n if j == -1 else j + 3
            else:
                i += 1
                while i < n:
                    if src[i] == "\\":
                        i += 2
                        continue
                    if src[i] == '"':
                        i += 1
                        break
                    i += 1
        else:
            out.append(src[i])
            i += 1
    return "".join(out)


def test_swift_files_balanced():
    """括号平衡：四个动过的文件，花括号/圆括号/方括号均成对。"""
    for path in (READER, COMPONENTS, STORE, APP):
        src = strip_comments(read(path))
        for open_c, close_c, name in (("{", "}", "braces"), ("(", ")", "parens"), ("[", "]", "brackets")):
            assert src.count(open_c) == src.count(close_c), (
                f"{path.name}: unbalanced {name}: "
                f"{src.count(open_c)} x '{open_c}' vs {src.count(close_c)} x '{close_c}'"
            )


def test_summary_has_timeout_failure_state_and_retry():
    """第 1 项：摘要加载 20 秒超时、失败态、重试按钮、每篇只触发一次。"""
    src = read(READER)
    assert "withTimeout(seconds: 20)" in src
    assert ".task(id: paper.id)" in src
    assert ".task { await loadSummary() }" not in src
    assert "case .failed(let reason)" in src
    assert 'Button("重试") { Task { await loadSummary() } }' in src
    assert "summaryState = .failed(" in src
    assert "withTimeout" in read(COMPONENTS)
    assert "ReaderTimeoutError" in read(COMPONENTS)


def test_download_and_pdf_have_timeout_and_progress():
    """第 1/3 项：下载 60 秒超时 + 进度文案；PDF 30 秒超时 + 失败态。"""
    reader = read(READER)
    comp = read(COMPONENTS)
    assert "withTimeout(seconds: 60)" in reader
    assert "正在下载 PDF" in reader
    assert "withTimeout(seconds: 30)" in comp
    assert "PDF 加载失败" in comp
    assert "PDFDocument(data:" in comp
    # 不再主线程同步拉远程 PDF，也不再用空白 sheet 冒充打开成功。
    # （去注释后断言：注释里会提到旧写法作根因说明。）
    assert "PDFDocument(url:" not in strip_comments(reader)
    assert "PDFDocument(url:" not in strip_comments(comp)
    assert "没有可打开的 PDF。" in reader
    assert "原文链接无效，无法打开。" in reader


def test_header_meta_abstract_are_components_with_fallbacks():
    """第 2 项：标题/元信息/摘要拆成独立组件，缺字段有兜底，长文本换行。"""
    comp = read(COMPONENTS)
    for name in ("PaperHeaderView", "PaperMetaView", "AbstractView"):
        assert f"struct {name}" in comp, f"{name} missing"
        assert name in read(READER), f"ReaderView does not use {name}"
    for fallback in ("作者未知", "期刊未知", "日期未知", "暂无摘要", "标题未知"):
        assert fallback in comp, f"fallback {fallback!r} missing"
    assert ".fixedSize(horizontal: false, vertical: true)" in comp
    assert ".textSelection(.enabled)" in comp


def test_real_ellipsis_menu_with_validated_actions():
    """第 3 项：工具栏有真的 ••• 菜单；三个操作先校验，不可用时明说。"""
    src = read(READER)
    assert 'systemImage: "ellipsis.circle"' in src
    assert "Menu {" in src
    for fn in ("requestDownload()", "requestOpenPDF()", "requestOpenOriginal()"):
        assert fn in src, f"{fn} not wired into the menu"
    assert "这篇论文没有提供 PDF，无法离线下载。" in src
    assert "这篇论文没有提供 PDF。" in src
    assert "这篇论文没有原文链接。" in src
    assert "原文链接无效，无法打开。" in src
    assert "已下载，可离线阅读。" in src
    assert "下载失败：" in src
    # DOI 含非法字符不再静默跌回：先做路径百分号编码。
    # （2026-11-30 细节轮：编码从 ReaderView 内联实现抽到共用的
    # `DOIURL.encodedPath`（UserFacingErrors.swift），按 `/` 分段编码，
    # 且 `?` / `#` 也编码——旧断言的整串 `.urlPathAllowed` 不再出现
    # 在 ReaderView 里，新行为比旧实现更严，不断言旧写法。）
    assert "DOIURL.url(for: doi)" in src
    helpers = read(USER_FACING_ERRORS)
    assert "enum DOIURL" in helpers
    assert 'allowed.remove(charactersIn: "?#")' in helpers
    assert "addingPercentEncoding(withAllowedCharacters: allowed)" in helpers
    # 下载无 PDF 时不再 guard-return 静默。
    assert "guard let remote = paper.pdfUrl else { return }" not in src


def test_highlights_and_notes_are_components_with_edit_delete():
    """第 4 项：高亮/笔记拆成独立组件，可编辑、可删除；剪贴板粘贴入口。"""
    comp = read(COMPONENTS)
    reader = read(READER)
    for name in ("HighlightRowView", "HighlightEditorView", "PaperNoteEditorView"):
        assert f"struct {name}" in comp, f"{name} missing"
    assert "UIPasteboard.general.string" in comp
    assert "从剪贴板粘贴" in comp
    assert "editingHighlight" in reader
    assert "highlightPendingDelete" in reader
    assert "暂无笔记" in comp
    # 保存失败不再 try? 静默吞错。
    assert "try? modelContext.save()" not in reader
    assert "高亮保存失败" in reader


def test_paper_note_persisted_in_swiftdata():
    """第 4 项：整篇笔记有 StoredPaperNote + Store 方法 + 注册进 schema。"""
    store = read(STORE)
    assert "final class StoredPaperNote" in store
    assert "@Attribute(.unique) var paperID" in store
    for fn in ("savePaperNote", "deletePaperNote", "fetchPaperNote",
               "updateHighlight", "deleteHighlight"):
        assert f"static func {fn}" in store, f"Store.{fn} missing"
    assert "StoredPaperNote.self" in read(APP)
    assert "PaperNoteEditorView" in read(READER)
    assert "savePaperNote()" in read(READER)


def test_referenced_symbols_exist():
    """引用核对：两文件用到的跨文件符号在 iOS 树里确实存在。"""
    tree = "\n".join(p.read_text(encoding="utf-8") for p in IOS.rglob("*.swift"))
    for symbol in (
        "KeywordChipRow", "SFFont.paperTitleLarge", "SFColor.tertiaryBackground",
        "AISummaryProvenanceLabel", "AIInterpretationCache", "AIConfigStore",
        "Deduplication.normalisedTitle", "StoredHighlight", "PaperNote",
        "SFSafariViewController", "PDFDocument", "PDFView",
    ):
        assert symbol in tree, f"referenced symbol {symbol!r} not found in iOS tree"


def test_no_personal_data_or_keys_in_ios_changes():
    """禁令：改动文件不含个人订阅清单、个人标识与真实 Key。"""
    for path in (READER, COMPONENTS, STORE, APP):
        src = read(path)
        for banned in ("FeedFlow", "literature-subscriptions", "pamuk",
                       "280", "520"):
            assert banned not in src, f"{path.name} contains {banned!r}"
        assert "sk-" not in src
