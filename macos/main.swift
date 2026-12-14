import AppKit
import Foundation

struct Match: Decodable {
    let team1, team2, status, url, event, stage, date_time: String
    let score: String?
    let streams: [String]

    func label(hidden: Bool, favorites: [String]) -> String {
        let favorite = favorites.contains {
            $0.caseInsensitiveCompare(team1) == .orderedSame ||
            $0.caseInsensitiveCompare(team2) == .orderedSame
        }
        let result = hidden ? "vs" : score ?? "vs"
        let prefix = status == "live" ? "●  " : ""
        let time = status == "upcoming" ? "    ·    \(date_time)" : ""
        return "\(prefix)\(favorite ? "★ " : "")\(team1)  \(result)  \(team2)\(time)"
    }
}

struct Section: Decodable {
    let name: String
    let matches: [Match]
}

struct Event: Decodable {
    let name, dates, url: String
}

struct Feed: Decodable {
    let version: Int
    let checked: String
    let stale, hideScores, notifications: Bool
    let favorites, errors: [String]
    let sections: [Section]
    let events: [Event]

    static func decode(_ data: Data) throws -> Feed {
        let feed = try JSONDecoder().decode(Feed.self, from: data)
        guard feed.version == 1 else { throw CocoaError(.coderInvalidValue) }
        return feed
    }
    var live: Int {
        sections.flatMap(\.matches).filter { $0.status == "live" }.count
    }
}

// No shell interpolation. Every request runs the same locked CLI as the terminal.
func command(_ arguments: [String]) throws -> Data {
    guard let path = Bundle.main.infoDictionary?["VCTExecutable"] as? String else {
        throw CocoaError(.fileNoSuchFile)
    }
    let child = Process()
    child.executableURL = URL(fileURLWithPath: path)
    child.arguments = arguments
    let pipe = Pipe()
    child.standardOutput = pipe
    child.standardError = FileHandle.nullDevice
    child.standardInput = FileHandle.nullDevice
    try child.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    child.waitUntilExit()
    guard child.terminationStatus == 0 || (arguments.first == "feed" && !data.isEmpty) else {
        throw CocoaError(.executableLoad)
    }
    return data
}

@MainActor
final class MenuController: NSObject, NSApplicationDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let queue = DispatchQueue(label: "dev.jujucollins.vct.refresh")
    private var latest: Feed?
    private var loading = false
    private var warning: String?
    private var timer: Timer?

    func applicationDidFinishLaunching(_ notification: Notification) {
        item.button?.image = NSImage(systemSymbolName: "trophy", accessibilityDescription: "VCT")
        item.button?.imagePosition = .imageLeading
        reload()
        timer = Timer.scheduledTimer(timeInterval: 60, target: self,
            selector: #selector(automatic), userInfo: nil, repeats: true)
    }

    @objc private func automatic() { reload() }
    @objc private func refreshNow() { reload(refresh: true) }

    private func reload(refresh: Bool = false, change: [String]? = nil) {
        guard !loading else { return }
        loading = true
        if change != nil { latest = nil }
        render()
        queue.async {
            do {
                if let change { _ = try command(change) }
                let feed = try Feed.decode(command(refresh ? ["feed", "--refresh"] : ["feed"]))
                DispatchQueue.main.async {
                    self.loading = false
                    self.warning = feed.errors.first ?? (feed.stale ? "Using saved event list" : nil)
                    if feed.errors.isEmpty || feed.sections.contains(where: { !$0.matches.isEmpty })
                        || self.latest?.hideScores != feed.hideScores {
                        self.latest = feed
                    }
                    self.render()
                }
            } catch {
                DispatchQueue.main.async {
                    self.loading = false
                    self.warning = "Unable to load VCT. Check the project or rebuild the app."
                    self.render()
                }
            }
        }
    }

    @discardableResult
    private func entry(_ menu: NSMenu, _ text: String, _ selector: Selector? = nil,
                       key: String = "", value: Any? = nil) -> NSMenuItem {
        let line = NSMenuItem(title: text, action: selector, keyEquivalent: key)
        line.target = self
        line.representedObject = value
        menu.addItem(line)
        return line
    }

    private func link(_ menu: NSMenu, _ title: String, _ address: String) {
        guard let url = URL(string: address), url.scheme == "https" else { return }
        entry(menu, title, #selector(openURL(_:)), value: url)
    }

    private func matchItem(_ match: Match, _ feed: Feed, _ menu: NSMenu) {
        let label = match.label(hidden: feed.hideScores, favorites: feed.favorites)
        let line = entry(menu, label)
        line.toolTip = "\(match.event) · \(match.date_time)"
        let sub = NSMenu()
        entry(sub, match.event)
        if !match.stage.isEmpty { entry(sub, match.stage) }
        entry(sub, match.date_time)
        sub.addItem(.separator())
        link(sub, "Open on VLR", match.url)
        for (i, url) in match.streams.enumerated() {
            let host = URL(string: url)?.host ?? "Stream"
            link(sub, "Watch \(i + 1) · \(host)", url)
        }
        if !loading {
            sub.addItem(.separator())
            for team in [match.team1, match.team2] where team != "TBD" {
                let followed = feed.favorites.contains { $0.caseInsensitiveCompare(team) == .orderedSame }
                entry(sub, "\(followed ? "Unfollow" : "Follow") \(team)", #selector(change(_:)),
                    value: [followed ? "unfollow" : "follow", team])
            }
        }
        line.submenu = sub
    }

    private func render() {
        let menu = NSMenu()
        let count = latest?.live ?? 0
        item.button?.title = count > 0 ? " \(count) live" : " VCT"
        if loading { entry(menu, "Refreshing matches…") }
        if let warning { entry(menu, "⚠ \(warning)") }
        if let feed = latest {
            if let date = ISO8601DateFormatter().date(from: feed.checked) {
                entry(menu, "Updated \(date.formatted(date: .abbreviated, time: .shortened))")
            }
            for section in feed.sections {
                if section.matches.isEmpty && section.name != "Live now" && section.name != "My teams" {
                    continue
                }
                menu.addItem(.separator())
                entry(menu, section.name.uppercased())
                if section.matches.isEmpty {
                    entry(menu, section.name == "Live now" ? "No live matches" : "No followed matches scheduled")
                }
                for match in section.matches.prefix(6) { matchItem(match, feed, menu) }
                if section.matches.count > 6 {
                    let all = NSMenu()
                    for match in section.matches.dropFirst(6) { matchItem(match, feed, all) }
                    entry(menu, "More matches…").submenu = all
                }
            }
            if !feed.events.isEmpty {
                menu.addItem(.separator())
                let events = NSMenu()
                for event in feed.events {
                    link(events, event.name + (event.dates.isEmpty ? "" : " · " + event.dates), event.url)
                }
                entry(menu, "Upcoming events").submenu = events
            }
            if !loading {
                menu.addItem(.separator())
                entry(menu, "Hide scores", #selector(change(_:)), value: ["config", "set", "hide-scores", String(!feed.hideScores)]).state = feed.hideScores ? .on : .off
                entry(menu, "15-minute favorite alerts", #selector(change(_:)), value: ["config", "set", "notifications", String(!feed.notifications)]).state = feed.notifications ? .on : .off
            }
        }
        menu.addItem(.separator())
        if !loading { entry(menu, "Refresh now", #selector(refreshNow), key: "r") }
        entry(menu, "Quit VCT", #selector(quit), key: "q")
        item.menu = menu
    }

    @objc private func change(_ sender: NSMenuItem) {
        guard let args = sender.representedObject as? [String] else { return }
        reload(change: args)
    }

    @objc private func openURL(_ sender: NSMenuItem) {
        if let url = sender.representedObject as? URL { NSWorkspace.shared.open(url) }
    }

    @objc private func quit() { NSApp.terminate(nil) }
}

if CommandLine.arguments.contains("--check-cli") {
    let help = try command(["--help"])
    guard String(decoding: help, as: UTF8.self).contains("vct follow") else { exit(1) }
    print("VCT command found")
} else if CommandLine.arguments.contains("--check-feed") {
    let sample = try Feed.decode(FileHandle.standardInput.readDataToEndOfFile())
    print("Feed v\(sample.version) · \(sample.live) live · \(sample.sections.count) sections")
    for match in sample.sections.flatMap(\.matches) {
        print(match.label(hidden: sample.hideScores, favorites: sample.favorites))
    }
} else {
    MainActor.assumeIsolated {
        let app = NSApplication.shared
        let delegate = MenuController()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }
}
