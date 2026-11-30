import SwiftUI
import UIKit

/// Select-to-highlight abstract view — UITextView bridge (2026-11-30).
///
/// SwiftUI `Text` cannot report the selected range, so "select, then
/// highlight" is impossible with it: the old flow was select → copy →
/// paste into an editor. This bridge renders the abstract in a
/// `UITextView` instead:
///
/// - Long-press to select a passage; the system menu gains a "高亮" item
///   (next to Copy). Tapping it saves the highlight straight to
///   SwiftData — paperID + selected text + UTF-16 offset/length — with
///   no copy/paste round-trip.
/// - Saved ranges render with a yellow background (or the highlight's
///   own colour) in the text itself, immediately and after relaunch.
/// - Tapping a highlighted range opens it for note / delete (the same
///   editor sheet the highlights list uses).
///
/// The copy/paste editor ("添加" button + pasteboard) stays as a backup
/// for text that cannot be selected here, but it is no longer the main
/// flow and nothing in the UI teaches it as such.
///
/// Scope: the abstract only. The translation below it stays a SwiftUI
/// Text, and full text lives in the PDF reader, not as selectable text
/// — there is no other body text in Reader to bridge.
///
/// Implementation notes:
/// - TextKit 1 (explicit `NSTextContainer` init) so tap → character
///   index goes through `NSLayoutManager.characterIndex(for:in:)`.
/// - The attributed string is only rebuilt when the text or the
///   highlights actually change; rebuilding clears the in-progress
///   selection, so a naive `updateUIView` would eat the user's selection
///   on every SwiftUI re-render.
/// - A highlight with a stored range is painted exactly there (only when
///   the text at that range still matches); rows saved before the bridge
///   have no range and resolve by searching for their text.
struct HighlightableAbstractView: UIViewRepresentable {
    var text: String
    var highlights: [Highlight]
    // Plain (nonisolated) callbacks, called directly from UIKit code.
    // Deliberately NOT @MainActor-typed: the same bridge is also used by
    // FullTextSection (ReaderFullText.swift, another group's in-flight
    // file), which passes plain closures — @MainActor types here would
    // break its call site, and a `Task { @MainActor in ... }` hop cannot
    // capture a plain (non-Sendable) closure anyway. The calls are safe
    // without a hop: UIKit invokes menu actions and gesture actions on
    // the main thread, and the callbacks only ever run from those two
    // paths. If the callbacks are ever @MainActor-typed, every call
    // site (AbstractView AND FullTextSection) must change together.
    var onHighlightSelected: (NSRange, String) -> Void
    var onTapHighlight: (Highlight) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> HighlightSelectableTextView {
        let textView = HighlightSelectableTextView()
        textView.isEditable = false
        textView.isSelectable = true
        textView.isScrollEnabled = false
        textView.backgroundColor = .clear
        textView.textContainerInset = .zero
        textView.textContainer.lineFragmentPadding = 0
        textView.adjustsFontForContentSizeCategory = true
        textView.dataDetectorTypes = []
        textView.delegate = context.coordinator
        context.coordinator.textView = textView
        context.coordinator.parent = self
        let tap = UITapGestureRecognizer(
            target: context.coordinator,
            action: #selector(Coordinator.handleTap(_:)))
        tap.cancelsTouchesInView = false
        tap.delegate = context.coordinator
        textView.addGestureRecognizer(tap)
        textView.onHighlightSelected = { [weak coordinator = context.coordinator] range in
            guard let coordinator, let view = coordinator.textView else { return }
            let selected = (view.text as NSString).substring(with: range)
            // Direct call, no Task hop: the callback is a plain closure
            // (see the property comment — a hop cannot capture it), and
            // the menu action runs on the main thread, which is where
            // the SwiftUI state it writes lives.
            coordinator.parent?.onHighlightSelected(range, selected)
        }
        return textView
    }

    func updateUIView(_ uiView: HighlightSelectableTextView, context: Context) {
        context.coordinator.parent = self
        context.coordinator.textView = uiView
        let signature = Self.signature(text: text, highlights: highlights)
        guard context.coordinator.lastSignature != signature else { return }
        context.coordinator.lastSignature = signature
        uiView.attributedText = Self.attributedText(for: text, highlights: highlights)
        uiView.invalidateIntrinsicContentSize()
    }

    // MARK: - Attributed text

    static func attributedText(for text: String, highlights: [Highlight]) -> NSAttributedString {
        let attributed = NSMutableAttributedString(
            string: text,
            attributes: [
                .font: UIFont.preferredFont(forTextStyle: .body),
                .foregroundColor: UIColor.label,
            ])
        let nsText = text as NSString
        for highlight in highlights {
            if let range = resolvedRange(for: highlight, in: nsText) {
                attributed.addAttribute(
                    .backgroundColor,
                    value: highlightBackground(for: highlight.color),
                    range: range)
            }
        }
        return attributed
    }

    /// Where a highlight paints: the stored range when it still matches
    /// the stored text, otherwise the first occurrence of the text
    /// (legacy rows saved without a range). Nil when the text is gone.
    static func resolvedRange(for highlight: Highlight, in nsText: NSString) -> NSRange? {
        guard !highlight.text.isEmpty else { return nil }
        if let location = highlight.rangeLocation, let length = highlight.rangeLength,
           location >= 0, length > 0, location + length <= nsText.length {
            let range = NSRange(location: location, length: length)
            if nsText.substring(with: range) == highlight.text { return range }
        }
        let found = nsText.range(of: highlight.text)
        return found.location == NSNotFound ? nil : found
    }

    static func highlightBackground(for color: HighlightColor) -> UIColor {
        switch color {
        case .yellow: return UIColor.systemYellow.withAlphaComponent(0.45)
        case .green: return UIColor.systemGreen.withAlphaComponent(0.45)
        case .blue: return UIColor.systemBlue.withAlphaComponent(0.35)
        case .pink: return UIColor.systemPink.withAlphaComponent(0.35)
        }
    }

    private static func signature(text: String, highlights: [Highlight]) -> String {
        text + "|" + highlights.map {
            "\($0.id.uuidString):\($0.rangeLocation ?? -1):\($0.rangeLength ?? -1):\($0.text)"
        }.joined(separator: ";")
    }

    // MARK: - Coordinator
    //
    // Deliberately NOT @MainActor. The coordinator is a UIKit delegate /
    // gesture target: UIKit calls it from nonisolated ObjC code, and a
    // @MainActor class conforming to the nonisolated UITextViewDelegate /
    // UIGestureRecognizerDelegate protocols (plus an @objc selector target)
    // is an isolation-error risk under Swift 6 complete concurrency.
    // UIKit invokes delegates and gesture actions on the main thread, so
    // the plain-callback calls below already run where the SwiftUI state
    // they write lives; no hop is needed.
    final class Coordinator: NSObject, UITextViewDelegate, UIGestureRecognizerDelegate {
        weak var textView: HighlightSelectableTextView?
        var parent: HighlightableAbstractView?
        var lastSignature: String?

        /// Tap on a highlighted range opens it (note / delete). Taps
        /// elsewhere do nothing here — the text view still handles
        /// cursor placement and selection as usual.
        @objc func handleTap(_ gesture: UITapGestureRecognizer) {
            guard let textView, let parent else { return }
            let point = gesture.location(in: textView)
            let index = textView.layoutManager.characterIndex(
                for: CGPoint(x: point.x - textView.textContainerInset.left,
                             y: point.y - textView.textContainerInset.top),
                in: textView.textContainer,
                fractionOfDistanceBetweenInsertionPoints: nil)
            let nsText = textView.text as NSString
            guard index < nsText.length else { return }
            for highlight in parent.highlights {
                if let range = HighlightableAbstractView.resolvedRange(for: highlight, in: nsText),
                   NSLocationInRange(index, range) {
                    // Direct call, no Task hop: gesture actions run on
                    // the main thread (see the property comment).
                    parent.onTapHighlight(highlight)
                    return
                }
            }
        }

        func gestureRecognizer(
            _ gestureRecognizer: UIGestureRecognizer,
            shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
        ) -> Bool {
            true
        }
    }
}

/// UITextView with a "高亮" item in the selection menu.
///
/// `buildMenu(with:)` (iOS 16+) is the supported way to add an item: the
/// action only appears while there is a non-empty selection, next to the
/// standard Copy / Look Up items. After saving, the selection is cleared
/// so the menu does not linger over the freshly painted highlight.
///
/// The insertion is defensive: the item is added as a sibling of the
/// standard-edit menu when that menu is present in the builder, and
/// falls back to the end of the root menu when it is not (e.g. a
/// configuration where the standard edit menu is absent — without the
/// fallback the item would silently never appear). `buildMenu` is
/// re-invoked each time the menu is presented, so the non-empty
/// selection guard is re-evaluated per presentation.
final class HighlightSelectableTextView: UITextView {
    var onHighlightSelected: ((NSRange) -> Void)?

    init() {
        // An explicit text container selects TextKit 1, which is what
        // the tap → character-index lookup in the coordinator uses.
        super.init(frame: .zero, textContainer: NSTextContainer())
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func buildMenu(with builder: UIMenuBuilder) {
        super.buildMenu(with: builder)
        guard selectedRange.length > 0 else { return }
        let action = UIAction(title: "高亮", image: UIImage(systemName: "highlighter")) { [weak self] _ in
            guard let self else { return }
            let range = self.selectedRange
            self.onHighlightSelected?(range)
            self.selectedRange = NSRange(location: NSMaxRange(range), length: 0)
        }
        if builder.menu(for: .standardEdit) != nil {
            // `insertSibling(_:afterMenu:)` 只接受 `UIMenu`，不接受 `UIAction`
            // （2026-11-30 编译修复：直接传 action 会报 Cannot convert
            // value of type 'UIAction' to expected argument type 'UIMenu'）。
            // 包一层无标题菜单再插 sibling，语义不变：“高亮”仍插在标准
            // 编辑菜单后面。`insertChild` 那支接受 `UIMenuElement`，
            // 传 UIAction 本身即可，不用包。
            builder.insertSibling(UIMenu(title: "", children: [action]), afterMenu: .standardEdit)
        } else {
            builder.insertChild(action, atEndOfMenu: .root)
        }
    }
}
