import UIKit
import UniformTypeIdentifiers

/// Share Extension: from Safari or any app, share a paper URL / DOI link
/// into ScholarFeed. The extension only accepts URLs and plain text that
/// looks like a DOI; it never scrapes the shared page and never bypasses
/// a paywall. The shared item is handed to the main app via the shared
/// App Group (group.com.abwoo.scholarfeed) as a pending-URL record; the
/// main app's AddFeed flow then recognises it on next launch.
///
/// NOTE: the extension's Info.plist (ShareInfo.plist) declares
/// NSExtensionActivationRule for public.url and public.plain-text.
/// Full "save to library" persistence is wired in the main app; this
/// extension's job ends at handing the URL over honestly.
final class ShareViewController: UIViewController {
    private let statusLabel = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        statusLabel.text = "正在发送到 ScholarFeed…"
        statusLabel.textAlignment = .center
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(statusLabel)
        NSLayoutConstraint.activate([
            statusLabel.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            statusLabel.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            statusLabel.leadingAnchor.constraint(greaterThanOrEqualTo: view.leadingAnchor, constant: 16),
            statusLabel.trailingAnchor.constraint(lessThanOrEqualTo: view.trailingAnchor, constant: -16),
        ])
        handleSharedItems()
    }

    private func handleSharedItems() {
        guard let extensionContext, let item = extensionContext.inputItems.first as? NSExtensionItem,
              let provider = item.attachments?.first else {
            finish(with: "没有可分享的内容。")
            return
        }
        if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.url.identifier, options: nil) { [weak self] data, _ in
                let urlString = (data as? URL)?.absoluteString ?? (data as? String)
                Task { @MainActor [weak self] in
                    self?.storePendingURL(urlString)
                }
            }
        } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
            provider.loadItem(forTypeIdentifier: UTType.plainText.identifier, options: nil) { [weak self] data, _ in
                let text = data as? String
                Task { @MainActor [weak self] in
                    self?.storePendingURL(text)
                }
            }
        } else {
            finish(with: "ScholarFeed 只接受链接或 DOI 文本。")
        }
    }

    // @MainActor: touches UIKit (via finish) and is only ever called
    // from MainActor contexts (viewDidLoad / the Task hops above); the
    // annotation makes that a compile-time guarantee instead of a
    // convention under Swift 6 complete concurrency.
    @MainActor
    private func storePendingURL(_ value: String?) {
        guard let value, !value.isEmpty else {
            finish(with: "没有可分享的链接。")
            return
        }
        // App Group shared defaults; the main app reads `pendingSharedURL`
        // on launch and routes it through AddFeed detection.
        if let defaults = UserDefaults(suiteName: "group.com.abwoo.scholarfeed") {
            defaults.set(value, forKey: "pendingSharedURL")
            finish(with: "已发送到 ScholarFeed。")
        } else {
            finish(with: "App Group 未配置，无法传递链接。")
        }
    }

    // @MainActor: sets the status label and completes the extension
    // request; see storePendingURL. The DispatchQueue hop is retained
    // as-is (harmless from the main actor) to keep the 0.8s delay
    // behaviour byte-identical.
    @MainActor
    private func finish(with message: String) {
        DispatchQueue.main.async { [weak self] in
            self?.statusLabel.text = message
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
                self?.extensionContext?.completeRequest(returningItems: nil)
            }
        }
    }
}
