import XCTest

/// Plugin fix round (2026-11-30): the list must never go empty because a
/// data file failed to load, the backend must never wipe local plugins,
/// and delete / toggle must survive a relaunch (UserDefaults overrides).
///
/// Runs in the test bundle, where Plugins.json is NOT present — so
/// `loadCatalogue()` exercises the fallback path for real, not just the
/// happy path. Each test stashes and restores the overrides key so tests
/// never leak state into each other (or into the app's defaults).
final class PluginRegistryTests: XCTestCase {
    private let overridesKey = "scholarfeed.plugins.overrides"

    private func withCleanOverrides(_ body: () -> Void) {
        let saved = UserDefaults.standard.data(forKey: overridesKey)
        UserDefaults.standard.removeObject(forKey: overridesKey)
        defer {
            if let saved {
                UserDefaults.standard.set(saved, forKey: overridesKey)
            } else {
                UserDefaults.standard.removeObject(forKey: overridesKey)
            }
        }
        body()
    }

    // MARK: - Fallback catalogue

    func testFallbackCatalogueHasThreePlugins() {
        let catalogue = PluginRegistry.fallbackCatalogue()
        XCTAssertEqual(catalogue.map(\.id), ["exa", "obsidian", "zotero"])
    }

    func testFallbackCatalogueMatchesJSONFields() {
        let byID = Dictionary(uniqueKeysWithValues: PluginRegistry.fallbackCatalogue().map { ($0.id, $0) })
        XCTAssertEqual(byID["exa"]?.entryURL, "https://api.exa.ai")
        XCTAssertEqual(byID["exa"]?.requiresKey, true)
        XCTAssertEqual(byID["exa"]?.keyEnvVar, "EXA_API_KEY")
        XCTAssertEqual(byID["obsidian"]?.auth, "url_scheme")
        XCTAssertEqual(byID["obsidian"]?.configKeys, ["vault"])
        XCTAssertEqual(byID["zotero"]?.entryURL, "https://api.zotero.org")
        XCTAssertEqual(byID["zotero"]?.keyEnvVar, "ZOTERO_API_KEY")
    }

    func testLoadCatalogueNeverReturnsEmpty() {
        // In this bundle Plugins.json is absent, so this is the fallback
        // path; in the app bundle it is the file path. Either way the
        // list must hold the 3 plugins — never an empty list.
        let loaded = PluginRegistry.loadCatalogue()
        XCTAssertEqual(loaded.plugins.map(\.id), ["exa", "obsidian", "zotero"])
    }

    // MARK: - Non-destructive backend merge

    func testMergeBackendEmptyListKeepsLocal() {
        withCleanOverrides {
            let registry = PluginRegistry()
            XCTAssertEqual(registry.plugins.count, 3)
            registry.mergeBackendPlugins([])
            XCTAssertEqual(registry.plugins.map(\.id), ["exa", "obsidian", "zotero"])
            XCTAssertNotNil(registry.lastError)
        }
    }

    func testMergeBackendNeverDeletesLocal() {
        withCleanOverrides {
            let registry = PluginRegistry()
            var exaOnly = PluginRegistry.fallbackCatalogue().filter { $0.id == "exa" }
            exaOnly[0].enabled = true
            registry.mergeBackendPlugins(exaOnly)
            // exa picked up the backend's enabled flag; the other two
            // were never on the backend list and must still be here.
            XCTAssertEqual(registry.plugins.map(\.id), ["exa", "obsidian", "zotero"])
            XCTAssertEqual(registry.plugins.first { $0.id == "exa" }?.enabled, true)
            XCTAssertNil(registry.lastError)
        }
    }

    func testMergeBackendRespectsLocallyRemovedPlugin() {
        withCleanOverrides {
            let registry = PluginRegistry()
            registry.remove(id: "zotero")
            XCTAssertFalse(registry.plugins.contains { $0.id == "zotero" })
            // The backend still lists zotero (e.g. the DELETE push
            // failed): merging must not resurrect it.
            registry.mergeBackendPlugins(PluginRegistry.fallbackCatalogue())
            XCTAssertFalse(registry.plugins.contains { $0.id == "zotero" })
        }
    }

    func testMergeBackendAddsUnknownPlugin() {
        withCleanOverrides {
            let registry = PluginRegistry()
            var incoming = PluginRegistry.fallbackCatalogue()
            incoming.append(Plugin(id: "custom-x", name: "自备搜索",
                                   description: "", pluginType: "search",
                                   capabilities: [], auth: "api_key",
                                   entryURL: "https://example.org",
                                   requiresKey: true, keyEnvVar: nil, configKeys: []))
            registry.mergeBackendPlugins(incoming)
            XCTAssertTrue(registry.plugins.contains { $0.id == "custom-x" })
        }
    }

    // MARK: - Overrides survive relaunch

    func testOverridesSurviveReload() {
        withCleanOverrides {
            let first = PluginRegistry()
            first.setEnabled(id: "exa", enabled: true)
            first.remove(id: "zotero")
            // A fresh instance is a relaunch: same UserDefaults, new
            // in-memory state.
            let second = PluginRegistry()
            XCTAssertEqual(second.plugins.first { $0.id == "exa" }?.enabled, true)
            XCTAssertFalse(second.plugins.contains { $0.id == "zotero" })
            XCTAssertEqual(second.plugins.count, 2)
        }
    }

    func testRemoveThenReinstallBuiltin() {
        withCleanOverrides {
            let registry = PluginRegistry()
            registry.remove(id: "exa")
            XCTAssertEqual(registry.plugins.count, 2)
            registry.installBuiltin(id: "exa")
            XCTAssertEqual(registry.plugins.map(\.id).sorted(), ["exa", "obsidian", "zotero"])
        }
    }
}
