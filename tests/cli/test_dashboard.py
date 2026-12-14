"""Exercise the real Textual widgets without network or browser access."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from textual.widgets import Static

from valorant_matches.cli.dashboard import Board, Dashboard
from valorant_matches.cli.options import RunOptions
from valorant_matches.profile import ConfigManager
from valorant_matches.schedule import Fixture, Query, Schedule
from valorant_matches.scraping.details import Details
from valorant_matches.scraping.discovery import DiscoveredEvent, EventDiscovery
from valorant_matches.scraping.matches import FetchError, Match

MODULE = "valorant_matches.cli.dashboard"
EVENT = DiscoveredEvent(
    "VCT 2027: Americas Kickoff",
    "https://vlr.gg/event/matches/22/slug/",
    "22",
    "slug",
    "upcoming",
    "Dec 16–19",
    "americas",
)
MATCH = Match(
    "https://vlr.gg/123/a",
    "YFP",
    "ELEVATE",
    "live",
    "1 : 0",
    starts_at=datetime.now(UTC),
)
STREAM = "https://www.twitch.tv/valorant"


def sample() -> Schedule:
    """Include live, followed, upcoming and completed entries."""
    items = [Fixture(MATCH, EVENT, "Grand Final", (STREAM,))]
    for i in range(6):
        items.append(
            Fixture(
                Match(
                    f"https://vlr.gg/{i}/s",
                    "Alpha" if i == 0 else "Paper Rex",
                    "TBD",
                    "upcoming",
                    starts_at=datetime.now(UTC) + timedelta(hours=18 * i),
                ),
                EVENT,
            )
        )
    items.append(
        Fixture(
            replace(
                MATCH, url="https://vlr.gg/19/a", status="completed", score="2 : 0"
            ),
            EVENT,
        )
    )
    return Schedule([EVENT], items)


async def test_dashboard_navigation_and_spoilers(tmp_path: Path) -> None:
    """Switch tabs, reveal details, hide scores, resize and open a stream."""
    app = Dashboard(
        EventDiscovery(snapshot_dir=tmp_path), Query("dashboard"), RunOptions()
    )
    manager = ConfigManager(tmp_path / "prefs.json")
    with (
        patch(f"{MODULE}.load_schedule", return_value=sample()) as fetch,
        patch(
            f"{MODULE}.load_details",
            return_value=Details(MATCH, (STREAM,), ("Bind  13 – 7",)),
        ),
        patch(f"{MODULE}.ConfigManager", return_value=manager),
        patch(f"{MODULE}.webbrowser.open") as browser,
    ):
        async with app.run_test(size=(118, 34)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert app.current() == sample().fixtures[0]
            assert app.preview.display and "ELEVATE" in str(app.preview_text.content)
            await pilot.press("down")
            assert "TBD" in str(app.preview_text.content)
            await pilot.press("up")
            await pilot.press("tab")
            assert app.board.tab == 1
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            assert app.panel.display
            detail = app.query_one("#detail", Static)
            assert "Bind" in str(detail.content)
            await pilot.press("s", "w")
            assert "Bind" not in str(detail.content)
            assert "1 : 0" not in str(detail.content)
            browser.assert_called_once_with(STREAM)
            await pilot.resize_terminal(45, 16)
            await pilot.pause()
            assert not app.preview.display
            await pilot.press("escape", "1", "n")
            assert manager.load().favorite_teams == ["YFP"]
            assert app.board.opts.notify
            assert fetch.call_count == 1
            await pilot.press("r")
            await app.workers.wait_for_complete()
            assert fetch.call_args.args[1].refresh
            await pilot.press("q")


async def test_returning_home_starts_at_first_match(tmp_path: Path) -> None:
    """A previously selected event should not pull Home down to its last row."""
    app = Dashboard(
        EventDiscovery(snapshot_dir=tmp_path), Query("dashboard"), RunOptions()
    )
    with patch(f"{MODULE}.load_schedule", return_value=sample()):
        async with app.run_test(size=(56, 18)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.press("left")
            assert app.current() == EVENT
            await pilot.press("right")
            await pilot.pause()
            assert app.current() == sample().fixtures[0]
            assert app.entries.scroll_y == 0


def test_dashboard_outage_preserves_previous_frame() -> None:
    """A failed refresh cannot turn a previously loaded schedule into no matches."""
    board = Board(RunOptions())
    board.accept(sample())
    board.accept(Schedule(errors=[FetchError("x", "http", "Offline")]))
    assert board.schedule.fixtures and "Offline" in board.status
