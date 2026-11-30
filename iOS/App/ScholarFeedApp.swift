import SwiftUI
import SwiftData
import BackgroundTasks
import Network

/// ScholarFeed entry point.
/// iOS 26+, SwiftUI, Liquid Glass, black/white/grey minimal design.
///
/// This file owns three things that must stay together:
/// 1. the SwiftData container, created through the migration-safe factory
///    below (backup first, never delete the old store, in-memory fallback
///    + user alert on failure — see `makeModelContainer`);
/// 2. the background-refresh task (BGAppRefreshTask, identifier
///    `com.abwoo.scholarfeed.refresh`): silent, subscription-gated,
///    network-gated, never shows an error to the user;
/// 3. applying the in-app font-size / appearance choices
///    (AppearanceSettingsView) at the scene root.
@main
struct ScholarFeedApp: App {
    /// Background-refresh task identifier. Must match
    /// `BGTaskSchedulerPermittedIdentifiers` in Info.plist, or iOS
    /// refuses to launch the task at all.
    static let backgroundRefreshTaskID = "com.abwoo.scholarfeed.refresh"

    @State private var appState = AppState()
    @State private var modelContainer: ModelContainer
    /// Set only when the stored database failed to open (e.g. a
    /// SwiftData lightweight migration failed): the old store file is
    /// still on disk, this session runs on an in-memory container, and
    /// the alert tells the user not to uninstall the app.
    @State private var migrationFailureMessage: String?

    @AppStorage(AppearanceSettings.fontSizeKey) private var fontSizeRaw = FontSizeOption.standard.rawValue
    @AppStorage(AppearanceSettings.appearanceKey) private var appearanceRaw = AppearanceOption.system.rawValue

    private var fontSize: FontSizeOption {
        FontSizeOption(rawValue: fontSizeRaw) ?? .standard
    }

    private var appearance: AppearanceOption {
        AppearanceOption(rawValue: appearanceRaw) ?? .system
    }

    init() {
        let made = Self.makeModelContainer()
        _modelContainer = State(initialValue: made.container)
        _migrationFailureMessage = State(initialValue: made.failureMessage)
        Self.registerBackgroundRefresh()
        Self.scheduleBackgroundRefresh()
    }

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environment(appState)
                .modelContainer(modelContainer)
                .preferredColorScheme(appearance.colorScheme)
                .dynamicTypeSize(fontSize.dynamicTypeSize)
                .onAppear {
                    // Share Extension handoff: the extension writes
                    // `pendingSharedURL` into the App Group; the main app
                    // must read it at launch (see AppState.consumePendingSharedURL).
                    // Also covers a warm relaunch, not only cold start.
                    appState.consumePendingSharedURL()
                }
                .alert("数据库升级失败", isPresented: Binding(
                    get: { migrationFailureMessage != nil },
                    set: { if !$0 { migrationFailureMessage = nil } }
                ), presenting: migrationFailureMessage) { _ in
                    Button("知道了", role: .cancel) { }
                } message: { message in
                    Text(message)
                }
        }
    }

    // MARK: - Migration-safe ModelContainer (2026-11-30, D group)

    /// Application Support, where SwiftData keeps the default store
    /// (`default.store` + `-shm` / `-wal` sidecars).
    private static var applicationSupportURL: URL? {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
    }

    /// Creates the container with backup-before-open semantics:
    /// 1. if a store file already exists, copy `default.store` (+ sidecars)
    ///    into `ScholarFeedStoreBackups/<timestamp>/` first — the copies
    ///    are verified by size, a partial directory is removed, and
    ///    only the 5 newest backups are kept. A failed backup never
    ///    blocks launch, but it is recorded: if the open then fails too,
    ///    the alert says no backup was made this launch. The originals
    ///    are never touched, moved or deleted by this step;
    /// 2. try to open the stored container (SwiftData runs its lightweight
    ///    migration here for the columns added on 2026-11-30);
    /// 3. on failure, return an in-memory container for this session plus
    ///    a message for the alert. The old store stays on disk exactly as
    ///    it was, and the next launch retries the migration — nothing is
    ///    silently emptied and nothing is deleted. The user is told not
    ///    to uninstall the app, because uninstalling would delete the
    ///    preserved old database with it.
    static func makeModelContainer() -> (container: ModelContainer, failureMessage: String?) {
        let schema = Schema([StoredPaper.self, StoredSubscription.self, StoredCollection.self, StoredHighlight.self, StoredPaperNote.self, StoredReadLater.self])
        let storeURL = applicationSupportURL?.appendingPathComponent("default.store")
        var backupMade = true
        if let storeURL, FileManager.default.fileExists(atPath: storeURL.path) {
            backupMade = backupStoreFiles(storeURL: storeURL)
        }
        do {
            let configuration: ModelConfiguration
            if let storeURL {
                configuration = ModelConfiguration(schema: schema, url: storeURL)
            } else {
                configuration = ModelConfiguration(schema: schema)
            }
            let container = try ModelContainer(for: schema, configurations: [configuration])
            return (container, nil)
        } catch {
            let memoryConfiguration = ModelConfiguration(schema: schema, isStoredInMemoryOnly: true)
            // An in-memory container performs no I/O, so this cannot fail
            // in practice; try! keeps the return non-optional instead of
            // inventing a third failure path that has no container at all.
            let fallback = try! ModelContainer(for: schema, configurations: [memoryConfiguration])
            var message = "数据库升级失败，已保留旧数据，未删除任何内容。本次启动使用临时内存数据，订阅与收藏不会显示；重启 App 会再次尝试升级。请勿卸载 App（卸载会删除旧数据库）。（\(error.localizedDescription)）"
            if !backupMade {
                message += "注意：本次启动未能创建备份，旧数据仍在原位置，未删除。"
            }
            return (fallback, message)
        }
    }

    /// Copies the store files into a timestamped backup directory and
    /// verifies each copy (byte size must match the source). Returns
    /// false when the backup could not be made or verified — the caller
    /// still attempts the open (launch must never be blocked by a backup
    /// failure) but records it, and a partial directory is removed so a
    /// later launch never mistakes it for a good backup. Keeps at most
    /// 5 backup directories: older ones are deleted best-effort, so a
    /// backup on every launch (background-refresh launches back up too)
    /// cannot grow without bound.
    private static func backupStoreFiles(storeURL: URL) -> Bool {
        guard let supportURL = applicationSupportURL else { return false }
        let baseName = StoreBackup.backupName(for: Date())
        let backupsDir = supportURL.appendingPathComponent("ScholarFeedStoreBackups", isDirectory: true)
        var directory = backupsDir.appendingPathComponent(baseName, isDirectory: true)
        var suffix = 2
        while FileManager.default.fileExists(atPath: directory.path) {
            directory = backupsDir.appendingPathComponent("\(baseName)-\(suffix)", isDirectory: true)
            suffix += 1
        }
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let storeDir = storeURL.deletingLastPathComponent()
            for name in StoreBackup.storeFileNames {
                let source = storeDir.appendingPathComponent(name)
                guard FileManager.default.fileExists(atPath: source.path) else { continue }
                let dest = directory.appendingPathComponent(name)
                try FileManager.default.copyItem(at: source, to: dest)
                let sourceSize = (try FileManager.default.attributesOfItem(atPath: source.path)[.size] as? NSNumber)?.intValue
                let destSize = (try FileManager.default.attributesOfItem(atPath: dest.path)[.size] as? NSNumber)?.intValue
                guard sourceSize == destSize else {
                    throw NSError(domain: "ScholarFeedStoreBackup", code: 1,
                                  userInfo: [NSLocalizedDescriptionKey: "backup copy size mismatch for \(name)"])
                }
            }
            pruneStoreBackups(backupsDir: backupsDir, keep: 5)
            return true
        } catch {
            // Best-effort only: a failed backup must not block launch,
            // and the originals are never touched by this attempt.
            // Remove the partial directory so it is never mistaken
            // for a backup.
            try? FileManager.default.removeItem(at: directory)
            return false
        }
    }

    /// Deletes all but the `keep` newest backup directories (names are
    /// timestamps, so lexicographic order is chronological). Best-effort:
    /// a failure to list or delete never throws and never touches the
    /// newest backups.
    private static func pruneStoreBackups(backupsDir: URL, keep: Int) {
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: backupsDir.path) else { return }
        let dirs = names.sorted()
        guard dirs.count > keep else { return }
        for name in dirs.dropLast(keep) {
            try? FileManager.default.removeItem(at: backupsDir.appendingPathComponent(name))
        }
    }

    // MARK: - Background refresh (2026-11-30, D group)

    /// Registers the refresh task with the system. Called once, from
    /// init: registration must happen before the app finishes launching,
    /// or iOS never delivers the task.
    private static func registerBackgroundRefresh() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: backgroundRefreshTaskID, using: nil) { task in
            handleBackgroundRefresh(task)
        }
    }

    /// Books the next refresh slot, earliest one hour from now. The
    /// system decides the actual run time (battery, usage, connectivity)
    /// — one hour is a request, not a guarantee. Submitting when a
    /// request is already pending throws; that is ignored on purpose,
    /// it just means a slot is already booked.
    private static func scheduleBackgroundRefresh() {
        let request = BGAppRefreshTaskRequest(identifier: backgroundRefreshTaskID)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 60 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }

    /// Runs when iOS delivers the task. Re-schedules the next slot
    /// first, so a crash or expiry in this run cannot lose the next one.
    /// The task is completed exactly once (guarded by
    /// BackgroundTaskCompletion): on expiry it completes as failed,
    /// otherwise with the refresh result. Nothing here ever shows UI.
    private static func handleBackgroundRefresh(_ task: BGTask) {
        guard let refreshTask = task as? BGAppRefreshTask else {
            task.setTaskCompleted(success: false)
            return
        }
        scheduleBackgroundRefresh()
        let completion = BackgroundTaskCompletion(task: refreshTask)
        refreshTask.expirationHandler = {
            completion.complete(success: false)
        }
        Task {
            let success = await performBackgroundRefresh()
            completion.complete(success: success)
        }
    }

    /// One background refresh. Gates, in order:
    /// - no network → nothing to do (success: not a failure, no retry storm);
    /// - store unusable → fail quietly (old files are preserved by the
    ///   factory; there is no UI in the background to tell the user with,
    ///   and the next foreground launch shows the alert instead);
    /// - no subscriptions → nothing to do (an empty install must stay
    ///   empty; background work must never invent content);
    /// - otherwise `AppState.refreshToday()` with its normal rules: the
    ///   5-minute throttle, manual-frequency subscriptions skipped on
    ///   automatic runs, backend-first with local-RSS fallback, unread
    ///   counts only for genuinely new papers. Failures inside the
    ///   refresh only set the in-memory `lastRefreshError` — no alert,
    ///   no notification, no badge — the user just sees the reason in
    ///   Today's empty state on next foreground open.
    /// A fresh AppState is used (the foreground one belongs to the UI);
    /// the backend URL / AI-filter settings are re-read from UserDefaults
    /// because a fresh AppState starts with empty defaults.
    @MainActor
    private static func performBackgroundRefresh() async -> Bool {
        guard await isNetworkAvailable() else { return true }
        let made = makeModelContainer()
        guard made.failureMessage == nil else { return false }
        let context = ModelContext(made.container)
        let state = AppState()
        state.backendBaseURL = UserDefaults.standard.string(forKey: "scholarfeed.backendBaseURL") ?? ""
        state.aiFilteringEnabled = UserDefaults.standard.bool(forKey: "scholarfeed.aiFilteringEnabled")
        state.restorePersistedState(in: context)
        guard !state.subscriptions.isEmpty else { return true }
        await state.refreshToday()
        return true
    }

    /// One-shot network check: the first path update decides. No probe
    /// request is sent — this only asks the system whether a route is up.
    private static func isNetworkAvailable() async -> Bool {
        await withCheckedContinuation { continuation in
            let monitor = NWPathMonitor()
            monitor.pathUpdateHandler = { path in
                monitor.cancel()
                continuation.resume(returning: path.status == .satisfied)
            }
            monitor.start(queue: DispatchQueue.global(qos: .background))
        }
    }
}

/// Completes a BGTask exactly once, from any thread. `setTaskCompleted`
/// must be called exactly once per delivered task; calling it twice is a
/// programming error, and the expiration handler and the work Task race
/// each other, so the flag is lock-guarded. `@unchecked Sendable`: the
/// only shared state is the lock-guarded flag, and BGTask itself is
/// only ever touched through `setTaskCompleted`, which Apple documents
/// as callable from any thread.
private final class BackgroundTaskCompletion: @unchecked Sendable {
    private let lock = NSLock()
    private var completed = false
    private let task: BGTask

    init(task: BGTask) {
        self.task = task
    }

    func complete(success: Bool) {
        lock.lock()
        defer { lock.unlock() }
        guard !completed else { return }
        completed = true
        task.setTaskCompleted(success: success)
    }
}
