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
                .modelContainer(for: [StoredPaper.self, StoredSubscription.self, StoredHighlight.self])
        }
    }
}
