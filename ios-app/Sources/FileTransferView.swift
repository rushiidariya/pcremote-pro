import SwiftUI
import UniformTypeIdentifiers

struct FileTransferView: View {
    @EnvironmentObject var manager: ConnectionManager
    @State private var showImporter = false

    var body: some View {
        List {
            Section("Send File to PC") {
                Button {
                    showImporter = true
                } label: {
                    Label("Choose File from iPhone", systemImage: "arrow.up.doc")
                }
                if !manager.uploadStatus.isEmpty {
                    Text(manager.uploadStatus)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }

            Section {
                if manager.files.isEmpty {
                    Text("No files in PC Downloads/PCRemote yet.")
                        .foregroundStyle(.secondary)
                } else {
                    ForEach(manager.files) { item in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(item.name).font(.body)
                                Text(ByteCountFormatter.string(fromByteCount: Int64(item.size), countStyle: .file))
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                            if let url = manager.downloadURL(for: item.name) {
                                Link("Download", destination: url)
                                    .buttonStyle(.bordered)
                            }
                        }
                    }
                }
            } header: {
                HStack {
                    Text("PC Shared Folder")
                    Spacer()
                    Button("Refresh") {
                        Task { await manager.refreshFiles() }
                    }
                }
            }
        }
        .fileImporter(
            isPresented: $showImporter,
            allowedContentTypes: [.item],
            allowsMultipleSelection: false
        ) { result in
            if case .success(let urls) = result, let fileURL = urls.first {
                Task { await manager.uploadFile(url: fileURL) }
            }
        }
        .task {
            await manager.refreshFiles()
        }
    }
}
