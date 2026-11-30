import SwiftUI

/// 图表单独看（2026-11-30，Reader 第一档能力）。
///
/// 调 GET /api/v1/papers/{id}/figures，列出图与表（标题 + 说明），
/// 点一张进全屏查看（可缩放、双击还原）。没有图表时写
/// “这篇没有可单独查看的图表”，不编；没有单独图片的表（url 为
/// 空）只展示标题与说明，并明确说没有单独的图片，不给占位图。
/// 加载 30 秒超时，失败给中文原因 + 重试，与摘要/全文区同款
/// 状态机，一个区卡住不拖垮整页。

struct FiguresSection: View {
    var paper: Paper
    var backendBaseURL: String

    private enum FiguresState {
        case idle
        case loading
        case loaded([PaperFigure])
        case notFound
        case failed(String)
    }

    @State private var state: FiguresState = .idle
    @State private var selectedFigure: PaperFigure?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("图表").font(.headline)
            switch state {
            case .idle:
                Text("图表尚未加载。").font(.caption).foregroundStyle(.secondary)
            case .loading:
                ProgressView("正在加载图表…").font(.caption)
            case .loaded(let figures):
                if figures.isEmpty {
                    Text("这篇没有可单独查看的图表。")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    ForEach(figures) { figure in
                        figureRow(figure)
                    }
                }
            case .notFound:
                Text("后端找不到这篇论文，无法加载图表。")
                    .font(.caption).foregroundStyle(.secondary)
            case .failed(let reason):
                Text(reason).font(.caption).foregroundStyle(.secondary)
                Button("重试") { Task { await loadFigures() } }
                    .buttonStyle(.bordered)
            }
        }
        .task(id: paper.id) { await loadFigures() }
        .fullScreenCover(item: $selectedFigure) { figure in
            FigureDetailView(figure: figure)
        }
    }

    @ViewBuilder
    private func figureRow(_ figure: PaperFigure) -> some View {
        Button { selectedFigure = figure } label: {
            HStack(alignment: .top, spacing: 12) {
                if let imageURL = figure.imageURL {
                    AsyncImage(url: imageURL) { phase in
                        if case .success(let image) = phase {
                            image.resizable().scaledToFill()
                                .frame(width: 72, height: 72)
                                .clipped()
                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                        } else {
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .fill(Color.secondary.opacity(0.12))
                                .frame(width: 72, height: 72)
                                .overlay {
                                    Text(figure.typeLabel)
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                        }
                    }
                } else {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(Color.secondary.opacity(0.12))
                        .frame(width: 72, height: 72)
                        .overlay {
                            Text(figure.typeLabel)
                                .font(.caption).foregroundStyle(.secondary)
                        }
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(figure.typeLabel).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    Text(figure.caption.isEmpty ? "（无标题）" : figure.caption)
                        .font(.subheadline)
                        .fixedSize(horizontal: false, vertical: true)
                    if figure.imageURL == nil {
                        Text("这张表没有单独的图片，点开只看标题与说明。")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .buttonStyle(.plain)
    }

    private func loadFigures() async {
        guard !backendBaseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            state = .failed("图表暂不可用：未配置后端。可在设置里填写后端地址。")
            return
        }
        let client = APIClient(baseURLString: backendBaseURL)
        guard client.isConfigured else {
            state = .failed("图表暂不可用：后端地址无效，请在设置里检查。")
            return
        }
        state = .loading
        do {
            let response = try await withTimeout(seconds: 30) {
                try await client.fetchFigures(id: paper.id)
            }
            // 404（后端找不到这篇）时 response 为 nil：不再当作“没有图表”，
            // 而是单独的“后端找不到这篇论文”状态，与空图表区分。
            if let response {
                state = .loaded(response.figures)
            } else {
                state = .notFound
            }
        } catch {
            state = .failed("图表加载失败：\(error.userFacingMessage)")
        }
    }
}

// MARK: - 大图查看（全屏可缩放）

/// 全屏查看一张图/表：捏合缩放（1–5 倍）、拖动平移、双击还原、
/// 右上角关闭。有单独图片时显示图片；没有时只显示标题与说明，
/// 并明确说没有单独的图片。
private struct FigureDetailView: View {
    var figure: PaperFigure

    @Environment(\.dismiss) private var dismiss
    @State private var scale: CGFloat = 1
    @State private var lastScale: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var lastOffset: CGSize = .zero

    var body: some View {
        NavigationStack {
            Group {
                if let imageURL = figure.imageURL {
                    GeometryReader { proxy in
                        AsyncImage(url: imageURL) { phase in
                            switch phase {
                            case .success(let image):
                                image.resizable().scaledToFit()
                                    .frame(width: proxy.size.width, height: proxy.size.height)
                                    .scaleEffect(scale)
                                    .offset(offset)
                                    .gesture(
                                        MagnificationGesture()
                                            .onChanged { value in
                                                scale = max(1, min(5, lastScale * value))
                                            }
                                            .onEnded { _ in lastScale = scale }
                                    )
                                    .simultaneousGesture(
                                        DragGesture()
                                            .onChanged { value in
                                                offset = CGSize(
                                                    width: lastOffset.width + value.translation.width,
                                                    height: lastOffset.height + value.translation.height)
                                            }
                                            .onEnded { _ in lastOffset = offset }
                                    )
                                    .onTapGesture(count: 2) { resetZoom() }
                            case .failure:
                                Text("图片加载失败，请检查网络后重试。")
                                    .font(.caption).foregroundStyle(.secondary)
                            case .empty:
                                ProgressView("正在加载图片…").font(.caption)
                            @unknown default:
                                Text("图片暂不可用。").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("这张表没有单独的图片。")
                            .font(.caption).foregroundStyle(.secondary)
                        Text(figure.caption.isEmpty ? "（无标题）" : figure.caption)
                            .font(.body)
                    }
                    .padding()
                }
            }
            .navigationTitle("\(figure.typeLabel)：\(figure.caption.isEmpty ? "（无标题）" : figure.caption)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    if figure.imageURL != nil {
                        Button("还原") { resetZoom() }
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }

    private func resetZoom() {
        scale = 1
        lastScale = 1
        offset = .zero
        lastOffset = .zero
    }
}
