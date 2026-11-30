import Foundation

/// Store-backup naming for the migration-safe ModelContainer factory in
/// ScholarFeedApp.swift (2026-11-30, D group). Pure Foundation, in Core/
/// so the unit-test bundle can cover it: the one rule that must never
/// regress is that two backups never share a name — a second backup must
/// never overwrite the first, or a failed migration could destroy the
/// only copy of the old library.
///
/// The SwiftData default store is `default.store` (+ `-shm` / `-wal`
/// sidecars) under Application Support. The factory copies all three
/// files that exist into `ScholarFeedStoreBackups/<backupName>/` before
/// attempting to open the container, and on open failure leaves the
/// originals untouched and falls back to an in-memory container.
enum StoreBackup {
    /// Files that make up the default SwiftData store. All three are
    /// copied when present; a missing `-shm` / `-wal` is normal (clean
    /// shutdown) and is not an error.
    static let storeFileNames = ["default.store", "default.store-shm", "default.store-wal"]

    /// "ScholarFeedStoreBackup-20261130-170425": fixed UTC clock, one
    /// second resolution. Callers that back up twice within one second
    /// must disambiguate (the factory appends "-2", "-3", …); the name
    /// itself is only the timestamp part.
    static func backupName(for date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(secondsFromGMT: 0)
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        return "ScholarFeedStoreBackup-\(formatter.string(from: date))"
    }
}
