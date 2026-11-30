import XCTest
import Foundation

/// Tests for the appearance options behind AppearanceSettingsView
/// (2026-11-30, D group). The options live in Core/AppearanceOptions.swift
/// (Foundation only) precisely so this bundle — which compiles Core/
/// directly, with no app target — can cover them. The SwiftUI mapping to
/// DynamicTypeSize / ColorScheme lives in AppearanceSettingsView.swift and
/// is only verifiable by compiling the app on a Mac (see
/// Documentation/known-limitations.md §4e).

final class AppearanceOptionsTests: XCTestCase {

    func testFontSizeDefaultsToStandard() {
        XCTAssertEqual(FontSizeOption(rawValue: "standard"), .standard)
        // An unknown stored value (e.g. from a future version) must fall
        // back to standard, never crash the settings screen.
        XCTAssertNil(FontSizeOption(rawValue: "huge"))
    }

    func testFontSizeScalesAreOrderedAndStandardIsOne() {
        XCTAssertEqual(FontSizeOption.standard.scale, 1.0)
        XCTAssertLessThan(FontSizeOption.small.scale, FontSizeOption.standard.scale)
        XCTAssertGreaterThan(FontSizeOption.large.scale, FontSizeOption.standard.scale)
        // Symmetric steps: toggling twice returns to standard.
        XCTAssertEqual(FontSizeOption.small.scale + FontSizeOption.large.scale, 2.0, accuracy: 0.001)
    }

    func testAllFontSizesHaveDistinctRawValuesAndNames() {
        let raws = FontSizeOption.allCases.map(\.rawValue)
        XCTAssertEqual(Set(raws).count, raws.count)
        let names = FontSizeOption.allCases.map(\.displayName)
        XCTAssertEqual(Set(names).count, names.count)
    }

    func testAppearanceDefaultsToSystem() {
        XCTAssertEqual(AppearanceOption(rawValue: "system"), .system)
        XCTAssertNil(AppearanceOption(rawValue: "sepia"))
    }

    func testAppearancePrefersDarkMapping() {
        // nil is the only value that means "follow system": the scene
        // must pass nil to .preferredColorScheme, not .light.
        XCTAssertNil(AppearanceOption.system.prefersDark)
        XCTAssertEqual(AppearanceOption.light.prefersDark, false)
        XCTAssertEqual(AppearanceOption.dark.prefersDark, true)
    }

    func testAppStorageKeysAreDistinctAndStable() {
        // The keys are the contract between Settings, the view and the
        // app: renaming one silently splits the setting in two (the old
        // value stays unread under the old key). Pin them.
        XCTAssertEqual(AppearanceSettings.fontSizeKey, "scholarfeed.fontSize")
        XCTAssertEqual(AppearanceSettings.appearanceKey, "scholarfeed.appearance")
        XCTAssertNotEqual(AppearanceSettings.fontSizeKey, AppearanceSettings.appearanceKey)
    }
}

final class StoreBackupTests: XCTestCase {

    func testBackupNameHasFixedPrefixAndTimestamp() {
        let date = Date(timeIntervalSince1970: 1_796_058_000) // 2026-11-30 17:00:00 UTC
        let name = StoreBackup.backupName(for: date)
        XCTAssertTrue(name.hasPrefix("ScholarFeedStoreBackup-"))
        XCTAssertEqual(name, "ScholarFeedStoreBackup-20261130-170000")
    }

    func testBackupNamesDifferAcrossSeconds() {
        // The one rule that must never regress: two backups must never
        // share a name, or the second would overwrite the first — and a
        // failed migration could then destroy the only copy of the old
        // library. (Same-second collisions get a "-2" suffix in the
        // factory; the timestamp part alone must still differ per second.)
        let first = StoreBackup.backupName(for: Date(timeIntervalSince1970: 1_796_058_000))
        let second = StoreBackup.backupName(for: Date(timeIntervalSince1970: 1_796_058_001))
        XCTAssertNotEqual(first, second)
    }

    func testStoreFileNamesCoverTheDefaultStoreAndSidecars() {
        XCTAssertTrue(StoreBackup.storeFileNames.contains("default.store"))
        XCTAssertTrue(StoreBackup.storeFileNames.contains("default.store-shm"))
        XCTAssertTrue(StoreBackup.storeFileNames.contains("default.store-wal"))
    }
}
