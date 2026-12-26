import SwiftUI

@main
struct NebulaConsole: App {
    @StateObject private var model = ConsoleModel()

    var body: some Scene {
        Window("Nebula 发布控制台", id: "activity") {
            Dashboard(model: model)
                .ignoresSafeArea()
                .onAppear { if model.page == nil { model.loadSample() } }
                .onDisappear { model.disconnect() }
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentMinSize)
        .defaultSize(width: 1240, height: 804)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("搜索当前页") { NotificationCenter.default.post(name: .focusSearch, object: nil) }
                    .keyboardShortcut("f")
            }
        }
    }
}
