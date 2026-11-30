"""Plugin fix + small-text cleanup + select-to-highlight bridge (2026-11-30):
Swift static checks. No Xcode on this machine, so iOS changes are verified
by source assertions + bracket balance, as in the earlier static rounds;
true-device verification is still the user's job (see ACCEPTANCE.md).

Covers, in order:
1. Plugin entry is reachable: Settings title is Chinese, the plugin row is
   the FIRST section with a count, and no user-facing string says "内置插件".
2. Catalogue fallback: Plugins.json failing still yields the 3 plugins,
   and the failure reason is shown in the list.
3. Non-destructive backend merge: the backend may only merge state, never
   replace the local list or resurrect a deleted plugin.
4. Backend persistence: plugin_records table + write-through store, and no
   key column anywhere near it.
5. Small-text cleanup: every deleted wording is gone from the code; the
   data captions, failure reasons and empty-state guidance that must stay
   are still there.
6. Highlight bridge: UITextView file exists, menu item + save path +
   yellow rendering + tap-to-open are wired, the old copy/paste teaching
   is gone, and the new files are registered in the .xcodeproj.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_reader_static import read, strip_comments

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "iOS"

REGISTRY = IOS / "Core/PluginRegistry.swift"
MODELS = IOS / "Core/Models.swift"
SETTINGS = IOS / "Features/Settings/SettingsView.swift"
PLUGINS_VIEW = IOS / "Features/Settings/PluginListView.swift"
APPEARANCE = IOS / "Features/Settings/AppearanceSettingsView.swift"
AI_SETTINGS = IOS / "Features/Settings/AISettingsView.swift"
READER = IOS / "Features/Reader/ReaderView.swift"
COMPONENTS = IOS / "Features/Reader/ReaderComponents.swift"
BRIDGE = IOS / "Features/Reader/HighlightTextView.swift"
STORE = IOS / "Persistence/Store.swift"
SUB_DETAIL = IOS / "Features/Feeds/SubscriptionDetailView.swift"
SEARCH = IOS / "Features/Search/SearchView.swift"
LIBRARY = IOS / "Features/Library/LibraryView.swift"
ADD_FEED = IOS / "Features/AddFeed/AddFeedView.swift"
PBXPROJ = IOS / "ScholarFeed.xcodeproj/project.pbxproj"
PROJECT_YML = IOS / "project.yml"
BACKEND_MODELS = REPO / "Backend/models.py"
BACKEND_STORE = REPO / "Backend/plugins/store.py"


def swift_sources(root: Path = IOS):
    return sorted(p for p in root.rglob("*.swift"))


# --- 1. Plugin entry is reachable ---

def test_settings_title_is_chinese_and_plugin_row_is_first():
    src = read(SETTINGS)
    assert 'navigationTitle("设置")' in src
    assert 'navigationTitle("Settings")' not in src
    assert "个插件" in src
    # The plugin row sits above the backend section: first Section in the Form.
    assert src.index('Text("插件")') < src.index('Section("后端")')
    # The count re-reads after coming back from the list, or it goes stale.
    assert "pluginRegistry.load()" in src


def test_no_builtin_plugin_wording_anywhere():
    """No user-facing string says "内置插件" / "内置清单": the three are
    just provided, deletable, toggleable. (Code identifiers like
    isBuiltin / installBuiltin are fine — they are not shown.)"""
    for path in swift_sources():
        for line in read(path).splitlines():
            stripped = line.strip()
            if stripped.startswith("//"):
                continue
            assert "内置插件" not in line, f"{path.name}: {line.strip()}"
            assert "内置清单" not in line, f"{path.name}: {line.strip()}"


# --- 2. Catalogue fallback ---

def test_catalogue_fallback_has_three_plugins_and_error_surfaced():
    src = read(REGISTRY)
    assert "static func fallbackCatalogue()" in src
    for pid in ('"exa"', '"obsidian"', '"zotero"'):
        assert pid in src
    assert "static func loadCatalogue() -> (plugins: [Plugin], error: String?)" in src
    assert "catalogueError" in src
    view = read(PLUGINS_VIEW)
    assert "registry.catalogueError" in view
    assert 'Section("插件清单")' in view


# --- 3. Non-destructive backend merge ---

def test_backend_merge_is_non_destructive():
    src = read(REGISTRY)
    assert "func mergeBackendPlugins(_ backend: [Plugin])" in src
    assert "mergeBackendPlugins(decoded.plugins)" in src
    # The old destructive shape (backend list becomes the whole list) is gone.
    assert "plugins = decoded.plugins" not in src
    assert "var merged = decoded.plugins" not in src
    # An empty backend list changes nothing; a locally removed plugin is
    # never resurrected.
    assert "guard !backend.isEmpty" in src
    assert "overrides.removedBuiltinIDs.contains(incoming.id)" in src


# --- 4. Backend persistence ---

def test_backend_plugin_records_table_and_write_through():
    models = read(BACKEND_MODELS)
    assert 'class PluginRecord' in models
    assert '__tablename__ = "plugin_records"' in models
    store = read(BACKEND_STORE)
    for name in ("_upsert_record", "_delete_row", "reload_from_db",
                 "configure_database", "reset_plugin_store"):
        assert name in store, f"store.py missing {name}"
    # Keys never get a column: the only key-ish names are the env-var NAME
    # (key_env_var) and the requires_key bool, neither of which holds a secret.
    block = models.split("class PluginRecord")[1]
    columns = re.findall(r"^    (\w+): Mapped", block, flags=re.M)
    assert not {"api_key", "key", "secret"} & set(columns), columns


# --- 5. Small-text cleanup: deleted wording is gone ---

DELETED_WORDING = [
    # (file, exact deleted wording)    (PLUGINS_VIEW, "插件只做清单里的适配器"),
    (PLUGINS_VIEW, "自定义插件只记录名字"),
    (SETTINGS, "AI 解读只在 Reader 里点了"),
    (SETTINGS, "ScholarFeed 不爬取 Google Scholar"),
    (SETTINGS, "订阅由用户自行添加；OPML 导入/导出在 Feeds 页。"),
    (SETTINGS, "未配置后端时，应用以本地 RSS 直拉模式工作。"),
    (SETTINGS, "关闭时显示全部订阅论文，不悄悄删任何一篇。"),
    (APPEARANCE, "在系统字号的基础上整体放大或缩小"),
    (APPEARANCE, "“跟随系统”时随 iOS 的浅色/深色切换"),
    (APPEARANCE, "这是一段预览文字"),
    (AI_SETTINGS, "不写死任何一家模型"),
    (AI_SETTINGS, "设备未配 Key 但配了后端时"),
    (SUB_DETAIL, "换地址后订阅本身不变"),
    (SEARCH, "你保存过的搜索词，点一下直接搜。"),
    (LIBRARY, "找不到对应的论文（可能已不在今日日报与收藏中）"),
    (READER, "抽取式摘要，仅复用摘要中的原句"),
    (READER, "未拿到全文的字段写“未核实”"),
    (READER, "Zotero 跳转：用上方"),
    (READER, "无法离线下载或阅读 PDF"),
    (READER, "本应用不绕过付费墙"),
    (READER, "复制后点“添加”，从剪贴板粘贴为摘录"),
    (COMPONENTS, "在摘要里长按选中文字、复制后点这里粘贴。"),
    (ADD_FEED, "新建的订阅会放进所选分类"),
    (ADD_FEED, "ScholarFeed 不代登、不保存你的账号密码"),
    (ADD_FEED, "不会把首页本身当作订阅建起来"),
    (ADD_FEED, "DOI 本身没有 RSS 订阅源，暂无法建成订阅"),
    (ADD_FEED, "关键词订阅暂无 RSS 订阅源"),
]


def test_deleted_small_text_has_no_remnant():
    for path, wording in DELETED_WORDING:
        assert wording not in read(path), f"{path.name} still has: {wording}"


KEPT_WORDING = [
    # Data captions, failure reasons and empty-state guidance stay.
    (IOS / "Features/Feeds/FeedsView.swift", "上次检查："),
    (REGISTRY, "未连接：未配置 API Key"),
    (PLUGINS_VIEW, "Key 已保存，不回显；重新粘贴可替换。"),
    (PLUGINS_VIEW, "用户 ID 在 zotero.org/settings/keys 页面可见。"),
    (READER, "暂无高亮。长按选中摘要里的文字，点“高亮”即可保存。"),
    (READER, "引擎："),
    (ADD_FEED, "所属簇："),
    (IOS / "Features/Library/LibraryView.swift", "在论文页点书签即可收藏。"),
    (IOS / "Features/Today/TodayView.swift", "还没有真实论文。去 Feeds 导入 OPML 或添加订阅"),
]


def test_necessary_small_text_still_there():
    for path, wording in KEPT_WORDING:
        assert wording in read(path), f"{path.name} lost necessary text: {wording}"


# --- 6. Highlight bridge ---

def test_highlight_bridge_file_and_wiring():
    assert BRIDGE.exists(), "HighlightTextView.swift missing"
    src = read(BRIDGE)
    for needle in (
        "UIViewRepresentable",
        "UITextView",
        "buildMenu(with:",
        '"高亮"',
        "highlighter",
        ".backgroundColor",
        "characterIndex",
        "resolvedRange",
        "rangeLocation",
        "isScrollEnabled = false",
        "isEditable = false",
    ):
        assert needle in src, f"bridge missing: {needle}"
    # The abstract renders through the bridge; the bridge hands the range
    # back and Reader saves it with the offset.
    assert "HighlightableAbstractView" in read(COMPONENTS)
    reader = read(READER)
    assert "saveHighlightFromSelection(range:" in reader
    assert "rangeLocation: range.location, rangeLength: range.length" in reader
    assert "StoredHighlight(highlight: highlight)" in reader
    # Offsets persist: the model + the SwiftData row both carry them.
    assert "var rangeLocation: Int?" in read(MODELS)
    assert "var rangeLocation: Int?" in read(STORE)
    # The old teaching is gone: nothing tells the user to copy/paste anymore.
    assert "复制后点" not in reader
    assert "复制后点" not in read(COMPONENTS)
    assert "选中→复制→粘贴" not in reader
    # The pasteboard editor stays as a backup, labelled as such.
    assert "备用：摘要里选不中的文字可从这里粘贴。" in read(COMPONENTS)


def test_new_files_registered_in_project():
    pbx = read(PBXPROJ)
    for name in ("HighlightTextView.swift", "ReaderComponents.swift",
                 "PluginRegistryTests.swift", "PluginRegistry.swift"):
        assert name in pbx, f"{name} not in project.pbxproj"
    # project.yml ScholarFeedTests excludes no longer drop PluginRegistry:
    # the XCTest file needs it compiled into the test bundle. (The widget
    # and share-extension targets still exclude it — correctly, they must
    # not compile it — so scope this to the Tests target block.)
    yml = read(PROJECT_YML)
    tests_block = yml.split("ScholarFeedTests:")[1]
    tests_excludes = tests_block.split("excludes:")[1].split("settings:")[0]
    assert "PluginRegistry.swift" not in tests_excludes
    # Every Swift file on disk is registered (ReaderComponents was the one
    # missing before this round).
    for path in swift_sources():
        assert path.name in pbx, f"{path} not registered in project.pbxproj"


# --- Bracket balance for every file touched this round ---

TOUCHED = [
    REGISTRY, MODELS, SETTINGS, PLUGINS_VIEW, APPEARANCE, AI_SETTINGS,
    READER, COMPONENTS, BRIDGE, STORE, SUB_DETAIL, SEARCH, LIBRARY,
    ADD_FEED, IOS / "Tests/PluginRegistryTests.swift",
]


def test_touched_swift_files_balanced():
    for path in TOUCHED:
        src = strip_comments(read(path))
        for open_c, close_c, name in (("{", "}", "braces"), ("(", ")", "parens"), ("[", "]", "brackets")):
            assert src.count(open_c) == src.count(close_c), (
                f"{path.name}: unbalanced {name}: "
                f"{src.count(open_c)} x '{open_c}' vs {src.count(close_c)} x '{close_c}'"
            )
