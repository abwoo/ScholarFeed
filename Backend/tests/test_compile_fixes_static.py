"""Compile fixes (2026-11-30): user-reported Xcode errors from the Mac build.

Swift static checks only — no Xcode on this machine, so iOS changes are
verified by source assertions + bracket balance, as in the earlier static
rounds; a real Xcode build on the user's Mac is still the verification
that counts. Covers the 16 errors the user pasted back, in order:

1-7. OPMLParser.swift (Widget/Share targets): `userFacingMessage` /
   `SafeURL` "not in scope". Root cause was NOT the app target — the app
   phase already had UserFacingErrors.swift. The Widget and Share
   extension phases compile OPMLParser.swift too but did NOT include
   UserFacingErrors.swift, so the same file failed there. Fixed by adding
   UserFacingErrors.swift to both extension Sources phases in the
   committed pbxproj (project.yml already includes Core wholesale, so a
   fresh `xcodegen generate` picks it up too).
8-9. AIClient.swift:187: `MainActor.run` async closure overload failure.
   Split: sync MainActor.run only for the availability check, session +
   respond in `Task { @MainActor in }` (compiles whether or not the
   FoundationModels APIs are MainActor-isolated in this SDK).
10. AIClient.swift:286: missing `try` on throwing parseProviderJSON.
11. ReadLater.swift:51: designated init delegating with self.init —
    now a `convenience init`.
12-15. SFDateFormatting.swift: `.abbreviated` / `.shortened` are
    FormatStyle members, not DateFormatter.Style members — whole file
    now uses `date.formatted(Date.FormatStyle(...).locale(zhCN))`.
16-17. HighlightTextView.swift:235/237: `insertSibling` takes a UIMenu,
    not a UIAction — the sibling branch now wraps the action in a
    UIMenu; the insertChild branch still passes the UIAction directly.
18-19. ReaderFullText.swift:154/155: a non-View statement (`parts.append`,
    returning `()`) inside a @ViewBuilder was read as a conditional View
    branch — the parts assembly moved to a plain helper; the @ViewBuilder
    keeps only the View. Sweep of the other new view files found no
    second instance (their @ViewBuilder bodies hold Views only; the
    `.append(` hits in ReaderView are plain String helpers, not builders).
20-23. Second batch (user rebuilt on the new main, 2026-11-30):
    ReaderView.swift:545: non-Sendable AppState escapes a MainActor
    context — `appState.backendBaseURL` was read inside withTimeout's
    @Sendable closure; fixed by hoisting the String out first.
    SubscriptionDetailView.swift:191 / AISettingsView.swift:148:
    redundant `await` before synchronous @MainActor calls (the callers
    are MainActor-isolated Views) — dropped.
    APIClient.swift:381: `var components` never mutated in post() —
    now `let` (the get() one at :338 IS mutated, left as `var`).
24. LibraryView.swift:289: the compiler could not type-check the whole
    SavedPapersListView.body in reasonable time (List + empty state with
    actions + ForEach row with Button/action+label closures, ternary
    icon/color, PaperRowView, toolbar, alert in one expression) — the
    row is now a separate SavedPaperRowView struct, the empty state and
    the toolbar are typed computed properties; display and behaviour
    unchanged. Sweep: ReaderView's body is already section-split,
    FeedsView rows are already SubscriptionRow, TodayView is small;
    LibraryView's other lists are plain rows without the nested
    ternary/selection logic — no second timeout-prone expression found.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_reader_static import read, strip_comments

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "iOS"

PBXPROJ = IOS / "ScholarFeed.xcodeproj/project.pbxproj"
OPML = IOS / "Core/OPMLParser.swift"
ERRORS = IOS / "Core/UserFacingErrors.swift"
AI_CLIENT = IOS / "Core/AIClient.swift"
READ_LATER = IOS / "Persistence/ReadLater.swift"
STORE = IOS / "Persistence/Store.swift"
DATE_FMT = IOS / "DesignSystem/SFDateFormatting.swift"
BRIDGE = IOS / "Features/Reader/HighlightTextView.swift"
FULLTEXT = IOS / "Features/Reader/ReaderFullText.swift"
READER_VIEW = IOS / "Features/Reader/ReaderView.swift"


def _sources_phases(pbxproj_text):
    """phase id -> set of 'X.swift in Sources' file names."""
    phases = {}
    for m in re.finditer(
        r"([0-9A-F]{24}) /\* Sources \*/ = \{\s*isa = PBXSourcesBuildPhase;"
        r"\s*buildActionMask.*?files = \((.*?)\);",
        pbxproj_text, re.S,
    ):
        phases[m.group(1)] = set(re.findall(r"(\S+\.swift) in Sources", m.group(2)))
    return phases


def test_user_facing_errors_in_all_four_sources_phases():
    """Errors 1-7: UserFacingErrors.swift must be in every Sources phase
    that compiles OPMLParser.swift (app, tests, widget, share)."""
    phases = _sources_phases(read(PBXPROJ))
    assert len(phases) == 4, f"expected 4 Sources phases, got {len(phases)}"
    for pid, files in phases.items():
        assert "UserFacingErrors.swift" in files, f"phase {pid} lacks UserFacingErrors.swift"
        assert "OPMLParser.swift" in files, f"phase {pid} lacks OPMLParser.swift"


def test_user_facing_errors_defines_both_symbols():
    """The definitions the extension targets were missing."""
    src = strip_comments(read(ERRORS))
    assert "extension Error {" in src
    assert "var userFacingMessage: String" in src
    assert "enum SafeURL {" in src
    assert "static func url(from string: String) -> URL?" in src


def test_opml_parser_still_uses_shared_helpers():
    """The fix is target membership, not ripping the helpers out of OPML.
    Raw read here: strip_comments blanks string literal contents, and
    these assertions contain literals (\"htmlUrl\")."""
    src = read(OPML)
    assert "parseError?.userFacingMessage" in src
    assert "SafeURL.url(from: xmlUrl)" in src
    assert 'attributeDict["htmlUrl"].flatMap(SafeURL.url(from:))' in src


def test_ai_client_no_async_main_actor_run():
    """Error 8: no async closure may be passed to MainActor.run."""
    src = strip_comments(read(AI_CLIENT))
    assert "try await MainActor.run" not in src
    # Sync availability check only, via MainActor.run.
    assert "MainActor.run {" in src
    assert "OnDeviceAvailability.unavailableReason(from: SystemLanguageModel.default.availability)" in src


def test_ai_client_session_call_in_main_actor_task():
    """Error 8 (cont.): session creation + respond live in Task @MainActor,
    which compiles whether or not the APIs are MainActor-isolated."""
    src = strip_comments(read(AI_CLIENT))
    assert "Task { @MainActor in" in src
    assert "LanguageModelSession()" in src
    assert "try await session.respond(to: prompt)" in src
    # Logic unchanged: availability checked first, same error type/message.
    assert "throw AIClientError.onDeviceUnavailable(reason.message)" in src
    assert "Self.splitOnDeviceResponse(response.content)" in src


def test_ai_client_parse_provider_json_has_try():
    """Error 10: throwing call was missing try."""
    src = strip_comments(read(AI_CLIENT))
    assert "return try Self.parseProviderJSON(content, paper: paper" in src


def test_read_later_paper_init_is_convenience():
    """Error 11: designated init must not delegate with self.init."""
    src = strip_comments(read(READ_LATER))
    assert "convenience init(paper: Paper, source: ReadLaterSource" in src
    assert "self.init(paperID: paper.id, source: source, addedAt: addedAt)" in src
    # Exactly one call site; its signature is unchanged.
    assert src.count("StoredReadLater(paper: paper, source: source)") == 1


def test_no_model_designated_init_delegates():
    """Sweep: no @Model class may delegate from a designated init."""
    for path in (STORE, READ_LATER):
        src = strip_comments(read(path))
        # self.init appears only inside a convenience init.
        for m in re.finditer(r"self\.init\(", src):
            before = src[: m.start()]
            last_init = before.rfind("init(")
            assert "convenience" in before[last_init - 30 : last_init], (
                f"{path.name}: self.init outside a convenience init"
            )


def test_date_formatting_uses_format_style():
    """Errors 12-15: .abbreviated/.shortened are FormatStyle members."""
    src = strip_comments(read(DATE_FMT))
    assert "dateStyle = .abbreviated" not in src
    assert "timeStyle = .shortened" not in src
    assert "dateStyle = .shortened" not in src
    assert "timeStyle = .abbreviated" not in src
    assert "Date.FormatStyle(date: .abbreviated, time: .omitted).locale(zhCN)" in src
    assert "Date.FormatStyle(date: .omitted, time: .shortened).locale(zhCN)" in src
    assert "Date.FormatStyle(date: .abbreviated, time: .shortened).locale(zhCN)" in src
    # zh_CN forcing is still there, in all three render paths.
    assert src.count(".locale(zhCN)") == 3


def test_no_date_formatter_style_misuse_anywhere():
    """Sweep: no other file puts FormatStyle members on DateFormatter.Style."""
    for path in sorted(IOS.rglob("*.swift")):
        if "Tests" in path.parts:
            continue
        src = strip_comments(read(path))
        assert "dateStyle = .abbreviated" not in src, str(path)
        assert "timeStyle = .shortened" not in src, str(path)
        assert "dateStyle = .shortened" not in src, str(path)
        assert "timeStyle = .abbreviated" not in src, str(path)


def test_highlight_menu_sibling_wraps_action_in_menu():
    """Errors 16-17: insertSibling takes UIMenu, insertChild takes the action.
    Raw read here: strip_comments blanks string literal contents, and
    the assertion contains the \"\" title literal."""
    src = read(BRIDGE)
    assert "builder.insertSibling(UIMenu(title: \"\", children: [action]), afterMenu: .standardEdit)" in src
    assert "builder.insertChild(action, atEndOfMenu: .root)" in src
    assert "builder.insertSibling(action," not in src


def test_menu_builder_sweep():
    """Sweep: every UIMenuBuilder call passes the right element type."""
    for path in sorted(IOS.rglob("*.swift")):
        src = strip_comments(read(path))
        for m in re.finditer(r"insertSibling\((.*?),", src):
            assert m.group(1).strip().startswith("UIMenu("), (
                f"{path}: insertSibling must take a UIMenu, got {m.group(1)!r}"
            )


def test_fulltext_source_line_keeps_logic_out_of_view_builder():
    """Errors 18-19: sourceLine must not compute inside @ViewBuilder."""
    src = read(FULLTEXT)
    assert "private func sourceParts(entry: FullTextCache.Entry, fromCache: Bool) -> [String]" in src
    assert "let parts = sourceParts(entry: entry, fromCache: fromCache)" in src
    # Display unchanged: same two parts, same separator, same View.
    assert 'parts.append("来源：\\(source)")' in src
    assert "本地缓存（于" in src and "7 天内有效" in src
    assert 'Text(parts.joined(separator: " · "))' in src


def _view_builder_bodies(src):
    """Bodies of @ViewBuilder-marked declarations, by brace matching.
    Runs on strip_comments output, so braces inside string literals
    are already gone and cannot confuse the depth count."""
    bodies = []
    for m in re.finditer(r"@ViewBuilder", src):
        j = src.find("{", m.end())
        if j < 0:
            continue
        depth = 0
        k = j
        while k < len(src):
            if src[k] == "{":
                depth += 1
            elif src[k] == "}":
                depth -= 1
                if depth == 0:
                    bodies.append(src[j : k + 1])
                    break
            k += 1
    return bodies


def test_no_non_view_statements_in_view_builders():
    """Sweep: no @ViewBuilder body in the new view files may contain the
    pattern that broke the build — a bare statement returning () used
    as a builder branch (one-line `if ... { x.append(`). The plain
    helper sourceParts() legitimately contains one; it is NOT marked
    @ViewBuilder, so it is out of scope here by construction."""
    view_files = [
        IOS / "Features/Reader/ReaderFullText.swift",
        IOS / "Features/Reader/ReaderQA.swift",
        IOS / "Features/Reader/ReaderFigures.swift",
        IOS / "Features/Reader/ReaderCitations.swift",
        IOS / "Features/Reader/ReaderCompare.swift",
        IOS / "Features/Library/ReadLaterView.swift",
        IOS / "Features/Library/ZoteroSyncView.swift",
        IOS / "Features/Reader/ObsidianExportSheet.swift",
    ]
    for path in view_files:
        src = strip_comments(read(path))
        for body in _view_builder_bodies(src):
            for m in re.finditer(r"if [^{]+\{\s*\w+\.append\(", body):
                raise AssertionError(
                    f"{path.name}: one-line if-append inside a ViewBuilder: {m.group(0)!r}"
                )


def test_reader_view_append_hits_are_plain_string_helpers():
    """The .append( hits in ReaderView.swift are NOT in ViewBuilders:
    readingEstimateText (String computed property) and bibTeX/ris
    (free String functions)."""
    src = read(READER_VIEW)
    assert "private var readingEstimateText: String {" in src
    assert "func bibTeX(for paper: Paper) -> String {" in src
    assert "func ris(for paper: Paper) -> String {" in src


# ---- Second batch: 4 user-reported errors + LibraryView type-check timeout ----

SUBSCRIPTION_DETAIL = IOS / "Features/Feeds/SubscriptionDetailView.swift"
AI_SETTINGS = IOS / "Features/Settings/AISettingsView.swift"
API_CLIENT = IOS / "Networking/APIClient.swift"
LIBRARY_VIEW = IOS / "Features/Library/LibraryView.swift"


def test_readerview_hoists_backend_base_url_out_of_sendable_closure():
    """ReaderView.swift:545: withTimeout's operation is @Sendable, so the
    non-Sendable AppState must not be captured inside it. The address is
    hoisted to a local String first; the closure only sees the String
    (plus Sendable client/paper/engine)."""
    src = read(READER_VIEW)
    assert "let backendBaseURL = appState.backendBaseURL" in src
    block = src[src.index("func runInterpretation"):]
    block = block[: block.index("} catch {")]
    # Split on the real call, not the word in the comment above it.
    closure = block.split("withTimeout(seconds: 60) {", 1)[1]
    assert "appState.backendBaseURL" not in closure, (
        "appState.backendBaseURL is still read inside the withTimeout closure"
    )
    assert "backendBaseURL: backendBaseURL" in closure


def test_subscription_detail_no_redundant_await():
    """SubscriptionDetailView.swift:191: `ingestDetailPapers` is a sync
    @MainActor method and load() is MainActor-isolated, so no await."""
    src = read(SUBSCRIPTION_DETAIL)
    assert "await appState.ingestDetailPapers" not in src
    assert "appState.ingestDetailPapers(result.papers, for: sub.id)" in src


def test_ai_settings_no_redundant_await():
    """AISettingsView.swift:148: `OnDeviceAvailability.current()` is a
    sync @MainActor static func and refreshOnDeviceStatus() is
    MainActor-isolated, so no await."""
    src = read(AI_SETTINGS)
    assert "await OnDeviceAvailability.current()" not in src
    assert "onDeviceStatus = OnDeviceAvailability.current()" in src


def test_api_client_post_components_is_let():
    """APIClient.swift:381: `var components` in post() is never mutated
    (only .url is read) — now `let`. The get() one at :338 IS mutated
    (queryItems assigned) and must stay `var`."""
    src = read(API_CLIENT)
    post = src[src.index("private func post"):]
    assert "let components = URLComponents(url: baseURL.appendingPathComponent(path)" in post
    assert "var components = URLComponents(url: baseURL.appendingPathComponent(path)" not in post
    get = src[: src.index("private func post")]
    assert "var components = URLComponents(url: baseURL.appendingPathComponent(path)" in get


def test_library_saved_row_extracted_from_list_body():
    """LibraryView.swift:289: the SavedPapersListView body timed out the
    type checker. The row is now a separate struct with explicit Bool
    inputs (no ternary icon/color logic left in the list body), the
    empty state and toolbar are typed computed properties."""
    src = read(LIBRARY_VIEW)
    assert "private struct SavedPaperRowView: View {" in src
    assert "SavedPaperRowView(" in src
    assert "private var emptyStateView: some View {" in src
    assert "private var toolbarContent: some ToolbarContent {" in src
    assert "private func handleRowTap(_ paper: Paper)" in src
    # The timeout-causing ternaries no longer live in the list body:
    # the row view takes plain Bools instead.
    assert 'selectedPaperIDs.contains(paper.id) ? "checkmark.circle.fill"' not in src
    assert "isSelected ? \"checkmark.circle.fill\" : \"circle\"" in src


def test_no_other_redundant_awaits_on_sync_mainactor_calls():
    """Sweep: no other `await` in front of a known-synchronous @MainActor
    call. (Async ones — refreshToday, Store.syncSubscriptions,
    RSSClient.fetchFeed — legitimately keep their await.)"""
    for path in [SUBSCRIPTION_DETAIL, AI_SETTINGS, READER_VIEW, IOS / "Features/Today/TodayView.swift"]:
        src = read(path)
        assert "await appState.ingestDetailPapers" not in src
        assert "await OnDeviceAvailability.current()" not in src
        assert "await PaperQAStore.append" not in src
        assert "await PaperComparisonStore.save" not in src
        assert "await AIInterpretationCache.save" not in src
