import SwiftUI
import SwiftData

/// Root view: four tabs — Today, Feeds, Search, Library — plus a sheet
/// reader and the Add Feed flow. Settings is reached from Today's toolbar
/// to keep the tab bar to four items.
struct ContentView: View {
    @Environment(AppState.self) private var appState
    @Environment(\.modelContext) private var modelContext

    var body: some View {
        TabView(selection: Binding(
            get: { appState.selectedTab },
            set: { appState.selectedTab = $0 }
        )) {
            Tab("Today", systemImage: "sun.max", value: AppState.Tab.today) {
                TodayView()
            }
            Tab("Feeds", systemImage: "list.bullet.rectangle", value: AppState.Tab.feeds) {
                FeedsView()
            }
            Tab("Search", systemImage: "magnifyingglass", value: AppState.Tab.search) {
                SearchView()
            }
            Tab("Library", systemImage: "books.vertical", value: AppState.Tab.library) {
                LibraryView()
            }
        }
        .tint(.primary)
        .onAppear {
            // Restore the persisted library (OPML import) on launch, so
            // imported groups and subscriptions survive restarts. No-op
            // when nothing was ever imported.
            appState.restorePersistedLibrary(in: modelContext)
        }
        .sheet(isPresented: Binding(
            get: { appState.isShowingAddFeed },
            set: { appState.isShowingAddFeed = $0 }
        )) {
            AddFeedView(initialInput: appState.pendingSharedURL ?? "")
        }
        .sheet(item: Binding(
            get: { appState.selectedPaper },
            set: { appState.selectedPaper = $0 }
        )) { paper in
            ReaderView(paper: paper)
        }
    }
}
