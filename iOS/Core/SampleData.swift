import Foundation

/// 出厂空白，无示例数据。
/// ScholarFeed 出厂为空状态：无预设分类、无预设订阅、无示例论文、
/// 无预设关键词簇。用户自己添加订阅或导入 OPML 后才有内容。
/// 保留类型骨架与静态成员名，供其他文件引用；内容一律为空。
enum SampleData {

    /// 出厂空白：无预设分类。
    static let collections: [Collection] = []

    /// 出厂空白：无预设订阅。
    static let subscriptions: [Subscription] = []

    /// 出厂空白：无示例论文。
    static let todayPapers: [Paper] = []

    /// 出厂空白：无预设关键词簇，用户自行定义。
    static let keywordClusters: [KeywordCluster] = []
}
