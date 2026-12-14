"""Textual home screen with Rich summaries for redirected output."""

import asyncio
import logging
import sys
import webbrowser
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from datetime import datetime
from threading import Thread

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Footer, OptionList, Static, Tab, Tabs
from textual.widgets.option_list import Option

from valorant_matches.cli.options import RunOptions
from valorant_matches.notifications import remind
from valorant_matches.output.companion import overview, upcoming_events
from valorant_matches.output.formatter import Formatter
from valorant_matches.profile import ConfigManager
from valorant_matches.schedule import Fixture, Query, Schedule, load_schedule, sections
from valorant_matches.scraping.client import TeamFilter
from valorant_matches.scraping.details import Details, load_details
from valorant_matches.scraping.discovery import DiscoveredEvent, EventDiscovery

ACCENT = "#ff5268"
MINT = "#51e5bc"
MUTED = "#8d9fb6"
WHITE = "#ecf2ff"
GOLD = "#f7c576"
logger = logging.getLogger("valorant_matches")


@dataclass
class Board:
    """Selection and display state. Background work never mutates this object."""

    opts: RunOptions
    schedule: Schedule = field(default_factory=Schedule)
    expanded: bool = False
    details: Details | None = None
    status: str = "Loading schedule…"
    refreshed: str = ""
    tab: int = 0

    def rows(self) -> list[tuple[str, Fixture | DiscoveredEvent | None]]:
        """Show the current tab, retaining informative empty sections."""
        groups = sections(self.schedule, self.opts.favorite_teams, self.opts.zone)
        # Home avoids duplicates, but a dedicated tab shows every relevant match.
        if self.tab == 2 and self.opts.favorite_teams:
            saved = TeamFilter(favorites=tuple(self.opts.favorite_teams))
            groups["My teams"] = [
                f for f in self.schedule.fixtures if saved.accepts(f.match)
            ]
        elif self.tab == 3:
            day = datetime.now().astimezone(self.opts.zone).date()
            groups["Today"] = [
                f
                for f in self.schedule.fixtures
                if f.match.starts_at
                and f.match.starts_at.astimezone(self.opts.zone).date() == day
            ]
        elif self.tab == 4:
            groups["Up next"] = [
                f for f in self.schedule.fixtures if f.match.status == "upcoming"
            ]
        rows: list[tuple[str, Fixture | DiscoveredEvent | None]] = []
        for i, (title, items) in enumerate(groups.items(), 1):
            if self.tab in (0, i):
                rows.append((title, None))
                rows.extend((title, f) for f in items)
        if self.tab in (0, 6):
            rows.append(("Upcoming events", None))
            rows.extend(
                ("Upcoming events", ev) for ev in upcoming_events(self.schedule)
            )
        return rows

    def accept(self, schedule: Schedule) -> None:
        """Keep the last usable view on an outage and retain the selected match."""
        self.status = ""
        if schedule.errors:
            self.status = f"Incomplete · {schedule.errors[0].message} · R to retry"
            if not schedule.fixtures and self.schedule.fixtures:
                return
        if schedule.stale:
            self.status = "Saved event list · discovery unavailable   " + self.status
        self.schedule = schedule
        self.refreshed = datetime.now().strftime("%H:%M:%S")

    def key(self, key: str, item: Fixture | DiscoveredEvent | None) -> None:
        """Apply preferences and browser actions to the selected match."""
        if key == "s":
            self.opts.hide_scores = not self.opts.hide_scores
        elif key == "n":
            self.opts.notify = not self.opts.notify
            self.status = (
                "Reminders on for this session"
                if self.opts.notify
                else "Reminders off for this session"
            )
        elif key == "o" and item:
            webbrowser.open(
                item.match.url if isinstance(item, Fixture) else overview(item)
            )
        elif isinstance(item, Fixture):
            if key == "w":
                links = self.details.streams if self.details else item.streams
                webbrowser.open(links[0] if links else item.match.url)
            elif key in ("1", "2"):
                name = item.match.team1 if key == "1" else item.match.team2
                if name == "TBD":
                    return
                config = ConfigManager()
                profile = config.load()
                removed = profile.remove_favorite_team(name)
                if not removed:
                    profile.add_favorite_team(name)
                try:
                    config.save(profile)
                except OSError as exc:
                    self.status = f"Could not save favorites · {exc}"
                    return
                self.opts.favorite_teams = list(profile.favorite_teams)
                self.status = f"{'Unfollowed' if removed else 'Following'} {name}"
                self.expanded = False
                self.details = None


def _match_line(f: Fixture, opts: RunOptions, width: int, selected: bool) -> Text:
    m = f.match
    day, clock = m.local_date_time(opts.zone)
    if m.starts_at:
        day = m.starts_at.astimezone(opts.zone).strftime("%b %d")
    time_label = (
        "LIVE"
        if m.status == "live"
        else f"{day}  {clock}"
        if m.status == "upcoming"
        else day
    )
    favorites = {t.casefold() for t in opts.favorite_teams}
    a, b = (
        ("★ " if name.casefold() in favorites else "") + name
        for name in (m.team1, m.team2)
    )
    score = "vs" if opts.hide_scores or not m.score else m.score
    line = Text("  › " if selected else "    ", style=f"bold {ACCENT}")
    line.append(
        f"{time_label:<23} " if width >= 82 else f"{time_label}  ",
        style=f"bold {ACCENT}" if m.status == "live" else MUTED,
    )
    line.append(a, style=f"bold {WHITE}")
    line.append(f"  {score}  ", style=MINT if score != "vs" else MUTED)
    line.append(b, style=f"bold {WHITE}")
    if width >= 86:
        line.append(f"    {f.event.name}", style=MUTED)
    if f.streams:
        line.append("  ▶", style=MINT)
    return line


def _detail_lines(board: Board, item: Fixture | DiscoveredEvent) -> list[Text]:
    if isinstance(item, DiscoveredEvent):
        return [
            Text(f"    {item.name}   ·   {item.dates}", WHITE),
            Text(f"    {overview(item)}", MINT),
            Text(
                f"    vct bracket --event {item.event_id}   ·   vct standings --event {item.event_id}",
                MUTED,
            ),
        ]
    lines = [
        Text(f"    {item.event.name}    {item.stage}    #{item.identifier}", GOLD),
        _match_line(item, board.opts, 80, True),
        Text(f"    {item.match.url}", MUTED),
    ]
    info = board.details
    for url in (info.streams if info else item.streams)[:3]:
        lines.append(Text(f"    ▶  {url}", MINT))
    if info and not board.opts.hide_scores:
        if info.maps:
            lines.append(Text("    " + "   /   ".join(info.maps), WHITE))
        if info.players:
            lines.append(
                Text(
                    "    PLAYER                      TEAM          ACS     K / D / A",
                    MUTED,
                )
            )
        for p in info.players:
            lines.append(
                Text(
                    f"    {p.name[:26]:<28}{p.team[:12]:<14}{p.acs:<8}{p.kills} / {p.deaths} / {p.assists}",
                    WHITE,
                )
            )
        if not info.maps and not info.players:
            lines.append(
                Text("    Map and player statistics have not been posted.", MUTED)
            )
    if board.opts.hide_scores:
        lines.append(Text("    Scores hidden  ·  S to reveal", GOLD))
    return lines


TABS = ("Home", "Live", "My teams", "Today", "Next", "Results", "Events")


def _heading(board: Board) -> Text:
    dt = datetime.now().astimezone(board.opts.zone)
    title = Text.assemble(
        ("  VCT  ", f"bold white on {ACCENT}"),
        ("   MATCH CENTER    ", f"bold {WHITE}"),
        (dt.strftime("%a %d %b   %H:%M %Z"), MUTED),
    )
    if board.opts.hide_scores:
        title.append("   SCORES HIDDEN", style=GOLD)
    if board.opts.notify:
        title.append("   ALERTS ON", style=MINT)
    return title


def _options(board: Board, width: int) -> list[Option]:
    rows = board.rows()
    options: list[Option] = []
    for i, (title, item) in enumerate(rows):
        if item is None:
            line = Text(
                f"  {title.upper()}",
                style=f"bold {ACCENT if title == 'Live now' else MINT}",
            )
            if i + 1 == len(rows) or rows[i + 1][1] is None:
                hint = (
                    "vct follow TEAM"
                    if title == "My teams" and not board.opts.favorite_teams
                    else "—"
                )
                line.append(f"    {hint}", style=MUTED)
            options.append(Option(line, disabled=True))
        elif isinstance(item, Fixture):
            options.append(
                Option(_match_line(item, board.opts, width, False), id=item.match.url)
            )
        else:
            line = Text(f"    {item.name}   ", WHITE)
            line.append(f"{item.dates}   #{item.event_id}", MUTED)
            options.append(Option(line, id=item.url))
    return options


async def _background[T](operation: Callable[[], T]) -> T:
    """Allow immediate quit even when VLR is stalled in retry backoff."""
    result: Future[T] = Future()

    def call() -> None:
        if result.set_running_or_notify_cancel():
            try:
                result.set_result(operation())
            except Exception as exc:
                logger.exception("Dashboard request failed")
                result.set_exception(exc)

    Thread(target=call, daemon=True).start()
    return await asyncio.wrap_future(result)


class Dashboard(App[int]):
    """Navigate one shared schedule without re-fetching on every keystroke."""

    TITLE = "VCT · Match Center"
    CSS = """
    Screen { background: #101622; color: #eaf0fb; }
    #mast { height: auto; padding: 1 2; background: #161f2e; }
    Tabs { height: 2; background: #161f2e; }
    Tab { color: #99abc2; padding: 0 2; }
    Tab.-active { color: #51e5bc; text-style: bold; }
    Tabs Underline { color: #51e5bc; }
    #list, #panel { height: 1fr; background: #101622; border: none; padding: 1; }
    #list:focus, #panel:focus { border: none; background-tint: transparent; }
    #list:focus > .option-list--option-highlighted { background: #253753; text-style: bold; }
    #list > .option-list--option-hover { background: #1a293d; }
    #list > .option-list--option-disabled { color: #51e5bc; }
    #summary { height: auto; padding: 0 2; color: #afc1d6; background: #1a2437; }
    #detail { height: auto; }
    #content { height: 1fr; }
    #list { width: 1fr; }
    #preview { width: 36; height: 1fr; padding: 1 2; margin: 1 1 1 0;
               background: #161f2e; border-top: heavy #ff5268; }
    #preview-text { height: auto; }
    Screen.narrow Tab { padding: 0 1; }
    Screen.narrow #mast { padding: 0 1; }
    Screen.narrow #list { padding: 0; }
    Footer { background: #161f2e; }
    """
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "reload", "Refresh"),
        Binding("tab,right", "next_tab(1)", "View", priority=True),
        Binding(
            "shift+tab,left", "next_tab(-1)", "Previous", priority=True, show=False
        ),
        Binding("escape", "back", "Back"),
        Binding("o", "use('o')", "Open"),
        Binding("w", "use('w')", "Watch"),
        Binding("s", "use('s')", "Scores"),
        Binding("n", "use('n')", "Alerts"),
        Binding("1", "use('1')", "Team 1"),
        Binding("2", "use('2')", "Team 2"),
    ]

    def __init__(
        self, discovery: EventDiscovery, request: Query, opts: RunOptions
    ) -> None:
        super().__init__()
        self.board = Board(opts)
        self.discovery = discovery
        self.request = request
        self.loading = False
        self.entries = OptionList(id="list")
        self.preview_text = Static(id="preview-text")
        self.preview = VerticalScroll(self.preview_text, id="preview", can_focus=False)
        self.content_area = Horizontal(self.entries, self.preview, id="content")
        self.panel = VerticalScroll(Static(id="detail"), id="panel")
        self.tabs = Tabs(*(Tab(name, id=f"t{i}") for i, name in enumerate(TABS)))
        self.mast = Static(id="mast")
        self.summary = Static(id="summary")
        self.rows_by_url: dict[str, Fixture | DiscoveredEvent] = {}

    def compose(self) -> ComposeResult:
        yield self.mast
        yield self.tabs
        yield self.content_area
        yield self.panel
        yield self.summary
        yield Footer()

    def on_mount(self) -> None:
        self.panel.display = False
        self.entries.focus()
        self.draw_board()
        self.fetch()
        self.set_interval(self.board.opts.interval, self.refresh_if_idle)

    def refresh_if_idle(self) -> None:
        if not self.loading:
            self.fetch()

    def current(self) -> Fixture | DiscoveredEvent | None:
        idx = self.entries.highlighted
        if idx is None:
            return None
        return self.rows_by_url.get(self.entries.get_option_at_index(idx).id or "")

    def on_option_list_option_highlighted(self) -> None:
        """Leave the schedule visible while inspecting a match on wider screens."""
        if not self.preview.display:
            return
        item = self.current()
        if isinstance(item, Fixture):
            m = item.match
            day, clock = m.local_date_time(self.board.opts.zone)
            text = Text(
                m.status.upper(), style=f"bold {ACCENT if m.status == 'live' else MINT}"
            )
            text.append(f"     #{item.identifier}\n\n", style=MUTED)
            text.append(f"{m.team1}\n", style=f"bold {WHITE}")
            text.append(
                "vs" if self.board.opts.hide_scores else m.score or "vs", style=GOLD
            )
            text.append(f"\n{m.team2}\n\n", style=f"bold {WHITE}")
            text.append(f"{item.event.name}\n", style=WHITE)
            text.append(f"{item.stage}\n\n", style=MUTED)
            text.append(f"{day}\n{clock}\n", style=WHITE)
            if item.streams:
                label = "stream" if len(item.streams) == 1 else "streams"
                text.append(f"\n▶  {len(item.streams)} {label}\n", style=MINT)
            text.append(
                "\nEnter   Match details\nW       Watch\n1 / 2   Follow a team",
                style=MUTED,
            )
        elif item:
            text = Text("TOURNAMENT\n\n", style=f"bold {MINT}")
            text.append(f"{item.name}\n{item.dates}\n\n", style=WHITE)
            text.append(f"Event #{item.event_id}\n\nO   Open bracket", style=MUTED)
        else:
            text = Text("MY TEAMS\n\n", style=f"bold {MINT}")
            text.append(
                "\n".join(self.board.opts.favorite_teams) or "vct follow TEAM",
                style=WHITE,
            )
        self.preview_text.update(text)

    def draw_board(self) -> None:
        """Replace visible options while keeping focus by URL across score updates."""
        previous = self.current()
        self.mast.update(_heading(self.board))
        self.rows_by_url = {
            (item.match.url if isinstance(item, Fixture) else item.url): item
            for _, item in self.board.rows()
            if item
        }
        self.preview.display = self.size.width >= 108
        options = _options(
            self.board, self.size.width - (38 if self.preview.display else 0)
        )
        self.entries.set_options(options)
        selected = (
            previous.match.url
            if isinstance(previous, Fixture)
            else previous.url
            if previous
            else None
        )
        if selected in self.rows_by_url:
            self.entries.highlighted = next(
                i for i, opt in enumerate(options) if opt.id == selected
            )
        else:
            self.entries.highlighted = next(
                (i for i, opt in enumerate(options) if not opt.disabled), None
            )
            self.board.expanded = False
            self.board.details = None
        self.panel.display = self.board.expanded
        self.content_area.display = not self.board.expanded
        self.on_option_list_option_highlighted()
        item = self.current()
        if self.board.expanded and item:
            self.query_one("#detail", Static).update(
                Text("\n").join(_detail_lines(self.board, item))
            )
            self.panel.focus()
        else:
            self.entries.focus()
        state = (
            self.board.status
            or f"Updated {self.board.refreshed}   ·   {self.board.opts.interval}s"
        )
        hint = "Esc back" if self.board.expanded else "↑↓ move   Enter details"
        message = (
            f"{state}    ·    {hint}    ·    1 / 2 follow"
            if self.size.width >= 78
            else self.board.status or hint
        )
        self.summary.update(Text(message, MUTED))

    def on_resize(self) -> None:
        if self.entries.is_mounted:
            self.screen.set_class(self.size.width < 70, "narrow")
            self.call_after_refresh(self.draw_board)

    def on_tabs_tab_activated(self, event: Tabs.TabActivated) -> None:
        self.board.tab = int((event.tab.id or "t0")[1:])
        # When returning from Events or Results, start Home at the first match
        # instead of scrolling down to the previously selected tournament.
        self.entries.highlighted = None
        self.action_back()
        self.entries.scroll_home(animate=False)

    def action_next_tab(self, offset: int) -> None:
        self.tabs.active = f"t{(self.board.tab + offset) % len(TABS)}"

    def action_back(self) -> None:
        self.board.expanded = False
        self.board.details = None
        self.draw_board()

    def action_use(self, key: str) -> None:
        self.board.key(key, self.current())
        self.draw_board()
        if key == "n" and self.board.opts.notify:
            self.alert_current()

    @work(group="notifications", exclusive=True)
    async def alert_current(self) -> None:
        """Check the reminder window immediately when alerts are enabled."""
        matches = [f.match for f in self.board.schedule.fixtures]
        favorites = list(self.board.opts.favorite_teams)
        await _background(lambda: remind(matches, favorites))

    def action_reload(self) -> None:
        if not self.loading:
            self.request = replace(self.request, refresh=True)
            self.fetch()

    @work(group="schedule")
    async def fetch(self) -> None:
        if self.loading:
            return
        self.loading = True
        self.board.status = (
            "Refreshing…" if self.board.refreshed else "Loading schedule…"
        )
        self.draw_board()
        try:
            request = replace(
                self.request, followed=tuple(self.board.opts.favorite_teams)
            )
            if self.board.opts.favorites_only:
                if not request.followed:
                    self.board.accept(Schedule())
                    self.board.status = "No followed teams · use vct follow TEAM"
                    self.draw_board()
                    return
                request = replace(
                    request, teams=replace(request.teams, favorites=request.followed)
                )
            self.request = replace(self.request, refresh=False)
            schedule = await _background(lambda: load_schedule(self.discovery, request))
            self.board.accept(schedule)
            self.draw_board()
            item = self.current()
            if self.board.expanded and isinstance(item, Fixture):
                self.fetch_details(item.identifier)
            if self.board.opts.notify:
                await _background(
                    lambda: remind(
                        [f.match for f in schedule.fixtures],
                        self.board.opts.favorite_teams,
                    )
                )
        except (OSError, ValueError, RuntimeError) as exc:
            self.board.status = f"Refresh failed · {exc}"
            self.draw_board()
        finally:
            self.loading = False

    def on_option_list_option_selected(self) -> None:
        item = self.current()
        if not item:
            return
        self.board.details = None
        self.board.expanded = True
        self.draw_board()
        self.panel.scroll_home(animate=False)
        if isinstance(item, Fixture):
            self.fetch_details(item.identifier)

    @work(group="details", exclusive=True)
    async def fetch_details(self, identifier: str) -> None:
        self.summary.update(Text("Loading match details…", GOLD))
        details = await _background(lambda: load_details(identifier))
        item = self.current()
        if (
            self.board.expanded
            and isinstance(item, Fixture)
            and item.identifier == identifier
        ):
            self.board.details = details
            self.draw_board()
            if not details:
                self.summary.update(Text("Could not load details · O opens VLR", GOLD))


def run_dashboard(
    discovery: EventDiscovery, q: Query, opts: RunOptions, out: Formatter
) -> int:
    """Start Textual in a terminal, otherwise print one readable snapshot."""
    if out.console.is_terminal and sys.stdin.isatty():
        return Dashboard(discovery, q, opts).run() or 0
    board = Board(opts)
    board.accept(load_schedule(discovery, q))
    if opts.notify:
        remind([f.match for f in board.schedule.fixtures], opts.favorite_teams)
    out.print(_heading(board))
    for option in _options(board, out.console.width):
        if isinstance(option.prompt, Text):
            out.print(option.prompt)
    if board.status:
        out.warning(board.status)
    return int(bool(board.schedule.errors))
