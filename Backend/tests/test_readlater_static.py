"""稍后读队列 + 阅读进度与预计时间（2026-11-30，第三档 C 组）：Swift 静态检查。

本机无 Xcode，iOS 改动只做静态检查（文件存在 + 模型字段 +
方法名 + 括号平衡 + 引用存在），见各测试 docstring；真机复核
仍待用户做。

覆盖两项：
1. 稍后读队列：StoredReadLater（paperID 唯一、addedAt、来源
   today/library）+ Store 扩展方法 + ReadLaterView（队列页、
   左滑删除、移到已读、Today 入口行）+ Reader 工具栏按钮；
   与收藏互不干扰：进队列不自动收藏，收藏不自动进队列。
2. 阅读进度与预计时间：ReadingProgress.swift（中文约 400 字/
   分钟、英文约 200 词/分钟，UI 标注“约 X 分钟”；
   进度 UserDefaults 按 paperID 存 0–1 + 最后阅读时间；
   ScrollViewReader + 锚点恢复；进度 ≥ 0.95 标已读）。
   进度只存本地，不上传、不进后端、不做多设备同步。
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "iOS"

READ_LATER = IOS / "Persistence/ReadLater.swift"
READ_LATER_VIEW = IOS / "Features/Library/ReadLaterView.swift"
READING_PROGRESS = IOS / "Features/Reader/ReadingProgress.swift"
READER = IOS / "Features/Reader/ReaderView.swift"
STORE = IOS / "Persistence/Store.swift"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_comments(src: str) -> str:
    """Strip // and /* */ comments without touching string literals.

    Same scanner as test_reader_static.py: a naive regex would eat
    `//` inside URL strings and break the balance count.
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


def test_new_files_exist():
    """三项新文件都在：模型 + 队列页 + 进度组件。"""
    for path in (READ_LATER, READ_LATER_VIEW, READING_PROGRESS):
        assert path.is_file(), f"{path} missing"


def test_swift_files_balanced():
    """括号平衡：三个新文件 + 改过的 ReaderView，花括号/圆括号/方括号均成对。"""
    for path in (READ_LATER, READ_LATER_VIEW, READING_PROGRESS, READER):
        src = strip_comments(read(path))
        for open_c, close_c, name in (("{", "}", "braces"), ("(", ")", "parens"), ("[", "]", "brackets")):
            assert src.count(open_c) == src.count(close_c), (
                f"{path.name}: unbalanced {name}: "
                f"{src.count(open_c)} x '{open_c}' vs {src.count(close_c)} x '{close_c}'"
            )


def test_read_later_model_fields():
    """第 1 项：StoredReadLater 有 paperID 唯一、addedAt、来源 today/library。"""
    src = read(READ_LATER)
    assert "final class StoredReadLater" in src
    assert "@Attribute(.unique) var paperID" in src
    assert "var addedAt: Date" in src
    assert "enum ReadLaterSource" in src
    assert "case today" in src
    assert "case library" in src
    assert "var sourceRaw: String" in src


def test_read_later_store_methods():
    """第 1 项：Store 扩展有队列的五个方法，队列持久化走 SwiftData。"""
    src = read(READ_LATER)
    assert "extension Store" in src
    for fn in ("addToReadLater", "removeFromReadLater", "isInReadLater",
               "fetchReadLater", "markReadLaterDone"):
        assert f"static func {fn}" in src, f"Store.{fn} missing"
    assert "FetchDescriptor<StoredReadLater>" in src
    assert "context.insert(StoredReadLater" in src
    assert "try context.save()" in src


def test_read_later_independent_from_saved():
    """第 1 项：与收藏互不干扰——队列代码不碰任何收藏状态与方法。

    收藏的唯一写入口是 Store.setPaperSaved / AppState.toggleSaved
    与 StoredPaper.isSaved；队列的加入/移出/标已读三条路都不许
    调用它们，也不许读写 isSaved。
    """
    src = read(READ_LATER)
    for banned in ("setPaperSaved", "toggleSaved", "isSaved"):
        assert banned not in src, f"ReadLater.swift touches saved state via {banned!r}"
    # 标已读只走 markPaperRead（已读口径），不走收藏。
    assert "markPaperRead(paper, in: context)" in src
    # Reader 的稍后读按钮与收藏按钮是两个独立 ToolbarItem。
    reader = read(READER)
    assert "toggleReadLater()" in reader
    assert "toggleSaved(paper)" in reader
    assert reader.count("ToolbarItem(placement: .topBarTrailing)") >= 3


def test_read_later_view_queue_page():
    """第 1 项：ReadLaterView 是独立队列页：左滑删除 + 移到已读 + 空状态。"""
    src = read(READ_LATER_VIEW)
    assert "struct ReadLaterView: View" in src
    assert "@Query" in src
    assert "StoredReadLater" in src
    assert "swipeActions(edge: .trailing" in src
    assert "swipeActions(edge: .leading" in src
    assert '"移出队列"' in src
    assert '"标为已读"' in src
    assert "removeFromReadLater" in src
    assert "markReadLaterDone" in src
    assert "ContentUnavailableView" in src
    assert "appState.selectedPaper = paper" in src


def test_read_later_today_entry_row():
    """第 1 项：Today 入口行存在，显示队列篇数，点进队列页。"""
    src = read(READ_LATER_VIEW)
    assert "struct ReadLaterTodayEntryRow: View" in src
    assert "NavigationLink" in src
    assert "ReadLaterView()" in src
    assert '"稍后读"' in src
    assert "queue.count" in src


def test_reading_time_estimate_rates_and_label():
    """第 2 项：预计时间口径中文 400 字/分钟、英文 200 词/分钟，UI 带“约 X 分钟”。

    （2026-11-30 细节轮：文案从“约 X 分钟（估算）”改为“约 X 分钟”，
    “约”字本身就是估算的意思，不再另加“（估算）”；无正文文案从
    “暂无正文，无法估算阅读时间。”改为“暂无全文，无法估算阅读时间。”。
    口径 400/200 与空文本不编数字的规则未变，不断言旧文案。）
    """
    src = read(READING_PROGRESS)
    assert "chineseCharactersPerMinute = 400" in src
    assert "englishWordsPerMinute = 200" in src
    assert "estimatedMinutes(for text:" in src
    assert "约 \\(minutes) 分钟" in src
    # 空文本不编数字。
    assert "return nil" in src
    assert "暂无全文，无法估算阅读时间。" in src


def test_reading_progress_local_only():
    """第 2 项：进度只存本地 UserDefaults，按 paperID 存 0–1 + 最后阅读时间。

    多设备同步明确不做：进度代码不碰同步、不上传、不进后端。
    """
    src = read(READING_PROGRESS)
    assert "UserDefaults.standard" in src
    assert '"scholarfeed.readingProgress.\\(paperID)"' in src
    assert "struct Entry: Codable" in src
    assert "var progress: Double" in src
    assert "var lastReadAt: Date" in src
    assert "finishedThreshold = 0.95" in src
    assert "progress(paperID: paperID) >= finishedThreshold" in src
    for banned in ("iCloud", "NSUbiquitous", "upload", "URLSession"):
        assert banned not in src, f"ReadingProgress.swift must stay local-only, found {banned!r}"


def test_reading_progress_restore_anchors():
    """第 2 项：恢复用 ScrollViewReader + 离散锚点；进度 ≥ 0.95 标已读。"""
    src = read(READING_PROGRESS)
    assert "enum ReadingProgressAnchor" in src
    for anchor in ("top", "quarter", "half", "threeQuarters", "bottom"):
        assert f"case {anchor}" in src, f"anchor {anchor} missing"
    assert "static func anchor(for progress:" in src
    reader = read(READER)
    assert "ScrollViewReader" in reader
    assert "restoreReadingPosition(proxy: proxy)" in reader
    assert "proxy.scrollTo(anchor.rawValue" in reader
    assert "recordReadingProgress(" in reader
    assert "ReadingProgressHeaderView(" in reader
    assert "ReadingProgress.finishedThreshold" in reader
    assert "readingProgressValue" in reader


def test_reader_read_later_button_wired():
    """第 1 项：Reader 工具栏有“稍后读”按钮，接 Store 队列方法，状态回读。"""
    src = read(READER)
    assert '"稍后读"' in src
    assert "isInReadLater" in src
    assert "Store.addToReadLater(paper, source:" in src
    assert "Store.removeFromReadLater(paperID: paper.id" in src
    assert "Store.isInReadLater(paperID: paper.id" in src


def test_referenced_symbols_exist():
    """引用核对：新文件用到的跨文件符号在 iOS 树里确实存在。"""
    tree = "\n".join(p.read_text(encoding="utf-8") for p in IOS.rglob("*.swift"))
    for symbol in (
        "StoredReadLater", "ReadLaterSource", "ReadingProgress",
        "ReadingProgressAnchor", "ReadingProgressHeaderView",
        "ReadLaterView", "ReadLaterTodayEntryRow",
        "searchCorpus(from:", "PaperRowView", "FullTextCache",
        "Store.markPaperRead", "ScrollViewProxy",
    ):
        assert symbol in tree, f"referenced symbol {symbol!r} not found in iOS tree"


def test_no_personal_data_or_keys_in_new_files():
    """禁令：新文件与改动不含个人订阅清单、个人标识与真实 Key。"""
    for path in (READ_LATER, READ_LATER_VIEW, READING_PROGRESS, READER):
        src = read(path)
        for banned in ("FeedFlow", "literature-subscriptions", "pamuk"):
            assert banned not in src, f"{path.name} contains {banned!r}"
        assert "sk-" not in src
