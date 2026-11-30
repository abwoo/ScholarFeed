import XCTest
import Foundation

/// 设备端 Apple Intelligence 不可用原因的文案映射回归测试（2026-11-30 细节轮）。
///
/// 只测与 SDK 无关的 `OnDeviceUnavailableReason` / `OnDeviceAvailability`，
/// mock 原因枚举值，不做真实模型调用、不读真机 availability，
/// 所以在没有 FoundationModels 的测试目标里也能跑。
/// 断言点：三种原因各有不同的中文原因 + 下一步；状态行按可用 / 不可用 /
/// 未读到三种情况显示；未来原因有通用兜底文案。
final class OnDeviceAvailabilityTests: XCTestCase {

    func testDeviceNotEligibleMessageNamesDeviceRequirement() {
        let message = OnDeviceUnavailableReason.deviceNotEligible.message
        XCTAssertTrue(message.contains("iPhone 15 Pro"))
        XCTAssertTrue(message.contains("M 芯片"))
        XCTAssertTrue(message.contains("换一台"))
    }

    func testAppleIntelligenceNotEnabledMessageNamesSettingsPath() {
        let message = OnDeviceUnavailableReason.appleIntelligenceNotEnabled.message
        XCTAssertTrue(message.contains("Apple Intelligence 与 Siri"))
        XCTAssertTrue(message.contains("打开"))
        XCTAssertTrue(message.contains("设备语言"))
    }

    func testModelNotReadyMessageTellsUserToWaitNotRetry() {
        let message = OnDeviceUnavailableReason.modelNotReady.message
        XCTAssertTrue(message.contains("Wi-Fi"))
        XCTAssertTrue(message.contains("等一会儿"))
        XCTAssertTrue(message.contains("不用反复点"))
    }

    func testThreeReasonsHaveDistinctMessages() {
        let messages = [
            OnDeviceUnavailableReason.deviceNotEligible.message,
            OnDeviceUnavailableReason.appleIntelligenceNotEnabled.message,
            OnDeviceUnavailableReason.modelNotReady.message,
        ]
        XCTAssertEqual(Set(messages).count, 3)
    }

    func testStatusLineShowsAvailableWhenAvailable() {
        XCTAssertEqual(OnDeviceAvailability(isAvailable: true, reason: nil).statusLine, "可用")
    }

    func testStatusLineShowsReasonWhenUnavailable() {
        let status = OnDeviceAvailability(isAvailable: false, reason: .appleIntelligenceNotEnabled)
        XCTAssertTrue(status.statusLine.hasPrefix("不可用："))
        XCTAssertTrue(status.statusLine.contains("Apple Intelligence 与 Siri"))
    }

    func testStatusLineShowsCheckingBeforeFirstRead() {
        XCTAssertEqual(OnDeviceAvailability(isAvailable: false, reason: nil).statusLine, "正在检查…")
    }

    func testUnknownReasonFallsBackToGenericMessage() {
        let message = OnDeviceUnavailableReason.unknown.message
        XCTAssertTrue(message.contains("改用通用 API 模型"))
        XCTAssertNotEqual(message, OnDeviceUnavailableReason.deviceNotEligible.message)
    }

    // MARK: - 设置页状态行：三种原因各自的文案都进状态行（2026-11-30 细节轮追加）

    func testStatusLineCarriesEachReasonMessage() {
        let cases: [(OnDeviceUnavailableReason, String)] = [
            (.deviceNotEligible, "iPhone 15 Pro"),
            (.appleIntelligenceNotEnabled, "Apple Intelligence 与 Siri"),
            (.modelNotReady, "Wi-Fi"),
        ]
        for (reason, fragment) in cases {
            let status = OnDeviceAvailability(isAvailable: false, reason: reason)
            XCTAssertTrue(status.statusLine.hasPrefix("不可用："), "reason: \(reason)")
            XCTAssertTrue(status.statusLine.contains(fragment), "reason: \(reason)")
        }
    }

    // MARK: - 兜底按钮：设备端失败后按 API 是否配齐分两种状态（2026-11-30 细节轮追加）

    func testFallbackRunsAPIDirectlyWhenAPIConfigured() {
        let action = OnDeviceFallback.action(apiEnabled: true, apiConfigured: true, backendConfigured: false)
        XCTAssertEqual(action, .runAPI)
        XCTAssertEqual(OnDeviceFallback.buttonTitle(for: .runAPI), "改用通用 API 模型解读")
    }

    func testFallbackRunsAPIViaBackendWhenKeyMissingButBackendConfigured() {
        // API 引擎没配直连 Key，但后端已配：interpret(engine: .api) 会走后端 Key，同样能跑。
        XCTAssertEqual(
            OnDeviceFallback.action(apiEnabled: true, apiConfigured: false, backendConfigured: true),
            .runAPI)
    }

    func testFallbackGoesToSettingsWhenAPINotConfigured() {
        let action = OnDeviceFallback.action(apiEnabled: true, apiConfigured: false, backendConfigured: false)
        XCTAssertEqual(action, .configureAPI)
        XCTAssertEqual(OnDeviceFallback.buttonTitle(for: .configureAPI), "去设置里配通用 API 模型")
    }

    func testFallbackHiddenWhenAPIEngineDisabled() {
        // API 引擎是用户在设置里主动关的：不给兜底、不替他开。
        XCTAssertNil(OnDeviceFallback.action(apiEnabled: false, apiConfigured: true, backendConfigured: false))
        XCTAssertNil(OnDeviceFallback.action(apiEnabled: false, apiConfigured: false, backendConfigured: false))
    }

    func testFallbackTitlesDifferBetweenStates() {
        XCTAssertNotEqual(
            OnDeviceFallback.buttonTitle(for: .runAPI),
            OnDeviceFallback.buttonTitle(for: .configureAPI))
    }
}
