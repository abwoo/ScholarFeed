import SwiftUI
import SwiftData

/// ScholarFeed entry point.
/// iOS 26+, SwiftUI, Liquid Glass, black/white/grey minimal design.
@main
struct ScholarFeedApp: App {
    @State private var appState = AppState()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environment(appState)
                .modelContainer(for: [StoredPaper.self, StoredSubscription.self, StoredCollection.self, StoredHighlight.self])
                .onAppear {
                    // Share Extension handoff: the extension writes
                    // `pendingSharedURL` into the App Group; the main app
                    // must read it at launch (see AppState.consumePendingSharedURL).
                    // Also covers a warm relaunch, not only cold start.
                    appState.consumePendingSharedURL()
                }
        }
    }
}
