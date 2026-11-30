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
            // Full launch restore (2026-11-30): persisted library, saved
            // papers, reading history, download index and the cached
            // Today list — so nothing imported, saved or read vanishes
            // on restart. No-op when nothing was ever persisted; first
            // launch stays empty. Also binds the ModelContext, so later
            // saves/reads from AppState reach SwiftData.
            appState.restorePersistedState(in: modelContext)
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
