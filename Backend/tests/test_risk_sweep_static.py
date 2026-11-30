"""Risk sweep (2026-11-30): compile / project-file / config / data risks.

Swift static checks only — no Xcode on this machine, so iOS changes are
verified by source assertions + bracket balance, as in the earlier static
rounds; true-device / Xcode verification is still the user's job.

Covers, in order:
1. Translation can be triggered twice: closing a translation clears the
   config so the next tap builds a fresh session (checker issue 2).
2. Highlight bridge Coordinator has no @MainActor (Swift 6 complete
   isolation risk), and buildMenu falls back when .standardEdit is absent.
3. App Groups entitlements exist for all three targets with the same group
   string the code uses (checker issue 1).
4. Project drift is gone: every disk Swift file is in some Sources phase,
   Widgets/Share each have 10, BUNDLE_LOADER is gone, Plugins.json is
   excluded from the extension + test targets in project.yml, the scheme
   has a Tests testable with coverage, DEVELOPMENT_TEAM is in the spec.
5. Migration backup is bounded (prune to 5) and reports failure instead
   of silently swallowing it; dedup scan pool has an upper cap.
"""
import plistlib
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_reader_static import read, strip_comments

REPO = Path(__file__).resolve().parents[2]
IOS = REPO / "iOS"

READER = IOS / "Features/Reader/ReaderView.swift"
BRIDGE = IOS / "Features/Reader/HighlightTextView.swift"
APP = IOS / "App/ScholarFeedApp.swift"
STORE_BACKUP = IOS / "Core/StoreBackup.swift"
PBXPROJ = IOS / "ScholarFeed.xcodeproj/project.pbxproj"
PROJECT_YML = IOS / "project.yml"
SCHEME = IOS / "ScholarFeed.xcodeproj/xcshareddata/xcschemes/ScholarFeed.xcscheme"
DEDUP = REPO / "Backend/deduplication/dedup.py"

GROUP = "group.com.abwoo.scholarfeed"


# --- 1. Translation re-trigger ---

def test_translation_close_clears_config():
    src = read(READER)
    m = re.search(r"translationConfig\?\.invalidate\(\)(.{0,400})", src, re.S)
    assert m, "invalidate() call not found"
    assert "translationConfig = nil" in m.group(1), (
        "closing a translation must nil the config or the next tap can "
        "never start a new session"
    )


# --- 2. Highlight bridge isolation + menu fallback ---

def test_highlight_coordinator_has_no_mainactor():
    src = strip_comments(read(BRIDGE))
    assert "@MainActor" not in src, (
        "Coordinator must not be @MainActor: it conforms to non-isolated "
        "ObjC delegate protocols under Swift 6 complete concurrency"
    )


def test_build_menu_falls_back_without_standard_edit():
    src = read(BRIDGE)
    assert "insertSibling" in src and "insertChild" in src
    assert "atEndOfMenu" in src and ".root" in src


# --- 3. App Groups entitlements ---

def test_entitlements_exist_for_all_targets_with_same_group():
    for rel in [
        "Resources/ScholarFeed.entitlements",
        "Widgets/ScholarFeedWidgets.entitlements",
        "Extensions/ShareExtension/ShareExtension.entitlements",
    ]:
        p = IOS / rel
        assert p.exists(), f"missing {rel}"
        with p.open("rb") as f:
            data = plistlib.load(f)
        assert data.get("com.apple.security.application-groups") == [GROUP]
    pbx = read(PBXPROJ)
    assert pbx.count("CODE_SIGN_ENTITLEMENTS") >= 6


# --- 4. Project drift ---

def test_every_disk_swift_file_is_in_some_sources_phase():
    pbx = read(PBXPROJ)
    phases = re.findall(
        r"/\* Sources \*/ = \{\s*isa = PBXSourcesBuildPhase;.*?files = \((.*?)\);",
        pbx, re.S,
    )
    assert len(phases) == 4, f"expected 4 Sources phases, got {len(phases)}"
    in_phases = set()
    for files in phases:
        in_phases |= set(re.findall(r"/\* (\S+\.swift) in Sources \*/", files))
    disk = {p.name for p in IOS.rglob("*.swift")}
    assert disk <= in_phases, f"swift files with no Sources phase: {sorted(disk - in_phases)}"


def test_extension_targets_have_eleven_sources_each():
    pbx = read(PBXPROJ)
    phases = re.findall(
        r"(\w{24}) /\* Sources \*/ = \{\s*isa = PBXSourcesBuildPhase;.*?files = \((.*?)\);",
        pbx, re.S,
    )
    by_id = {pid: files for pid, files in phases}
    # Widgets phase id 79E2EAF70A6EB32A0816E713, Share phase id 9789C8C3CCBCC9E5CE800E2B
    for pid in ("79E2EAF70A6EB32A0816E713", "9789C8C3CCBCC9E5CE800E2B"):
        names = re.findall(r"/\* (\S+\.swift) in Sources \*/", by_id[pid])
        # 11 since the 2026-11-30 compile fix: UserFacingErrors.swift was
        # added to both extension phases (OPMLParser.swift compiles there
        # and needs its userFacingMessage / SafeURL).
        assert len(names) == 11, f"phase {pid[:8]} has {len(names)} files, expected 11"
        assert "AppearanceOptions.swift" in names
        assert "StoreBackup.swift" in names
        assert "UserFacingErrors.swift" in names


def test_bundle_loader_gone_and_plugins_json_excluded():
    assert "BUNDLE_LOADER" not in read(PBXPROJ)
    yml = read(PROJECT_YML)
    assert yml.count("- Plugins.json") == 3, (
        "Plugins.json must be excluded from Widgets, Share and Tests"
    )
    assert "testTargets:" in yml
    assert "ScholarFeedTests" in yml
    assert yml.count("DEVELOPMENT_TEAM: 86D6K7A2LH") == 4


def test_scheme_has_tests_testable_with_coverage():
    tree = ET.parse(SCHEME)
    assert tree.getroot().find(".//TestableReference") is not None
    raw = read(SCHEME)
    assert 'codeCoverageEnabled = "YES"' in raw
    assert "ScholarFeedTests.xctest" in raw


# --- 5. Bounded backup + dedup cap ---

def test_store_backup_is_bounded_and_reports_failure():
    assert STORE_BACKUP.exists()
    app_src = read(APP)
    assert "pruneStoreBackups" in app_src
    assert "keep: 5" in app_src, "backup retention must be capped"
    assert "func backupStoreFiles(storeURL: URL) -> Bool" in app_src, (
        "backup must report success/failure instead of swallowing it"
    )


def test_dedup_scan_pool_has_upper_cap():
    src = read(DEDUP)
    assert "MAX_DEDUP_SCAN_POOL" in src
    assert "20000" in src
