"""Run real short commands against isolated settings and saved schedule data."""

import json
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from valorant_matches.cli.companion import dispatch
from valorant_matches.notifications import _send, remind
from valorant_matches.output.calendar import calendar_text
from valorant_matches.output.companion import feed
from valorant_matches.profile import ConfigManager
from valorant_matches.schedule import Fixture, Schedule
from valorant_matches.scraping.details import load_details, parse_details
from valorant_matches.scraping.discovery import DiscoveredEvent
from valorant_matches.scraping.matches import FetchError, Match

MODULE = "valorant_matches.cli.companion"
TIME = datetime(2026, 12, 17, 18, tzinfo=UTC)
EVENT = DiscoveredEvent(
    "VCT 2027: America Kickoff",
    "https://vlr.gg/event/matches/3180/slug/",
    "3180",
    "slug",
    "ongoing",
    "",
    "americas",
)
MATCH = Match(
    "https://vlr.gg/799041/yfp-vs-elevate",
    "YFP",
    "ELEVATE",
    "live",
    "1 : 0",
    starts_at=TIME,
)
STREAM = "https://www.twitch.tv/valorant"
SCHEDULE = Schedule([EVENT], [Fixture(MATCH, EVENT, "Round Robin", (STREAM,))])


@pytest.fixture
def prefs(tmp_path: Path) -> Iterator[ConfigManager]:
    manager = ConfigManager(tmp_path / "prefs.json")
    with (
        patch(f"{MODULE}.config_manager", manager),
        patch("valorant_matches.cli.app.config_manager", manager),
    ):
        yield manager


def test_follow_uses_classic_profile(prefs: ConfigManager) -> None:
    assert dispatch(["follow", "Paper", "Rex"]) == 0
    assert dispatch(["follow", "paper rex"]) == 0
    assert ConfigManager(prefs.config_path).load().favorite_teams == ["Paper Rex"]
    assert dispatch(["unfollow", "PAPER REX"]) == 0
    assert dispatch(["favorites"]) == 2


@pytest.mark.parametrize(
    "cmd",
    [
        "live",
        "today",
        "tomorrow",
        "team YFP",
        "h2h YFP ELEVATE",
        "favorites",
        "upcoming",
        "results",
        "standings",
        "bracket",
    ],
)
def test_short_commands(
    cmd: str, prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    prefs.load().add_favorite_team("YFP")
    with patch(f"{MODULE}.load_schedule", return_value=SCHEDULE) as loader:
        assert dispatch([*cmd.split(), "-r", "am", "--timezone", "UTC"]) == 0
    q = loader.call_args.args[1]
    assert q.view == cmd.split()[0] and q.region == "am"
    if cmd == "favorites":
        assert q.teams.favorites == ("YFP",)
    output = capsys.readouterr().out
    assert EVENT.name in output
    if cmd == "bracket":
        assert "Round Robin" in output
    if cmd == "live":
        assert STREAM in output


@pytest.mark.parametrize(
    "argv",
    [
        ["match", "abc"],
        ["team"],
        ["live", "x"],
        ["h2h", "YFP"],
        ["team", "   "],
        ["today", "--timezone", "Invalid/not_real"],
        ["--interval", "0"],
        ["--season", "1998"],
        ["today", "--event", "x"],
        ["live", "--watch", "--export", "json"],
        ["feed", "--watch"],
        ["calendar", "--export", "csv"],
        ["today", "-o", "file"],
    ],
)
def test_invalid_invocations(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        dispatch(argv)
    assert exc.value.code == 2


def test_hidden_json_and_feed(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    prefs.load().hide_scores = True
    with patch(f"{MODULE}.load_schedule", return_value=SCHEDULE):
        assert dispatch(["live", "--export", "json", "-o", "-"]) == 0
        assert json.loads(capsys.readouterr().out)["matches"][0]["score"] is None
        assert dispatch(["feed"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["hideScores"]
        match = data["sections"][0]["matches"][0]
        assert match["score"] is None and match["streams"] == [STREAM]
        assert dispatch(["feed", "--no-hide-scores"]) == 0
        assert "1 : 0" in capsys.readouterr().out
    assert MATCH.score == "1 : 0"


def test_head_to_head_and_records(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    result = replace(MATCH, status="completed", score="2 : 0")
    with patch(
        f"{MODULE}.load_schedule",
        return_value=Schedule([EVENT], [Fixture(result, EVENT)]),
    ):
        assert dispatch(["h2h", "YFP", "ELEVATE"]) == 0
        assert "1W" in capsys.readouterr().out
        assert dispatch(["standings", "--hide-scores"]) == 0
        assert "YFP" not in capsys.readouterr().out
        assert dispatch(["standings"]) == 0
        assert "YFP" in capsys.readouterr().out


def test_streams_maps_and_players(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    """Optional markup may be missing, and arbitrary hosts must never open."""
    html = (Path(__file__).parents[1] / "fixtures/vlr/completed.html").read_text(
        encoding="utf-8"
    )
    page = BeautifulSoup(
        html
        + """
        <div class="match-streams">
          <a href="https://www.twitch.tv/valorant">Twitch</a>
          <a href="//youtu.be/abc">YouTube</a>
          <a href="https://twitch.tv.example.com/a">Invalid</a>
          <a href="javascript:void(0)">Invalid</a>
        </div>
        <div class="vm-stats-game-header"><div class="map"><div>Bind</div></div>
        <div class="score">13</div><div class="score">10</div></div>
        <div class="vm-stats-game" data-game-id="all"><table class="mod-overview">
        <thead><tr><th>Player</th><th>ACS</th><th>K</th><th>D</th><th>A</th></tr></thead>
        <tbody><tr><td class="mod-player"><a class="text-of">[player]</a><div class="team">ABC</div></td>
        <td><span class="mod-both">255</span><span>140</span></td><td>20</td><td>15</td><td>2</td></tr></tbody></table></div>""",
        "lxml",
    )
    details = parse_details(page, MATCH.url)
    assert details and details.streams == (STREAM, "https://youtu.be/abc")
    assert details.maps == ("Bind  13 – 10",)
    assert details.players[0].acs == "255"
    with patch("valorant_matches.scraping.details.fetch_page", return_value=page):
        assert dispatch(["stats", "123"]) == 0
        text = capsys.readouterr().out
        assert "Bind" in text and "[player]" in text and "255" in text
        assert dispatch(["match", "123", "--hide-scores"]) == 0
        text = capsys.readouterr().out
        assert "Bind" not in text and "255" not in text and STREAM in text
    with pytest.raises(ValueError):
        load_details("no")


def test_calendar_export_escaping_and_stable_uid(
    prefs: ConfigManager, tmp_path: Path
) -> None:
    match = replace(
        MATCH, status="upcoming", score=None, team1="青" * 30 + ",;\\\nTeam"
    )
    schedule = Schedule(
        [EVENT], [Fixture(match, EVENT), Fixture(replace(match, starts_at=None), EVENT)]
    )
    data = calendar_text(schedule.fixtures)
    assert data.count("BEGIN:VEVENT") == 1
    assert "UID:vlr-799041@valorant-matches" in data
    assert "DTSTART:20261217T180000Z" in data
    assert all(len(line.encode()) <= 75 for line in data.splitlines())
    assert r"\,\;\\\nTeam" in data.replace("\r\n ", "")
    with patch(f"{MODULE}.load_schedule", return_value=schedule):
        path = tmp_path / "calendar.ics"
        assert dispatch(["calendar", "-o", str(path)]) == 0
        assert path.read_bytes().endswith(b"END:VCALENDAR\r\n")


def test_notifications_dedupe_and_rescheduling(tmp_path: Path) -> None:
    now = TIME - timedelta(minutes=15)
    m = replace(MATCH, status="upcoming", score=None)
    with patch(
        "valorant_matches.notifications._send", side_effect=[False, True, True]
    ) as alert:
        assert remind([m], ["Other"], now=now, directory=tmp_path) == 0
        assert (
            remind([m], ["yfp"], now=now - timedelta(seconds=1), directory=tmp_path)
            == 0
        )
        assert remind([m], ["yfp"], now=now, directory=tmp_path) == 0
        assert remind([m], ["YFP"], now=now, directory=tmp_path) == 1
        assert remind([m], ["YFP"], now=now, directory=tmp_path) == 0
        assert (
            remind(
                [replace(m, starts_at=TIME - timedelta(minutes=1))],
                ["YFP"],
                now=now,
                directory=tmp_path,
            )
            == 1
        )
        assert remind([m, MATCH], ["YFP"], now=TIME, directory=tmp_path) == 0
        assert alert.call_count == 3


@pytest.mark.parametrize("system", ["darwin", "win32", "linux"])
def test_alerts_pass_team_names_as_data(system: str) -> None:
    with patch.object(sys, "platform", system), patch("subprocess.run") as send:
        assert _send('Team "name"')
        assert send.call_args.kwargs["env"]["VCT_ALERT"] == 'Team "name"'
        assert not send.call_args.kwargs.get("shell")
        send.side_effect = OSError()
        assert not _send("unavailable")


def test_partial_feed_and_failed_query(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    with patch(
        f"{MODULE}.load_schedule",
        return_value=Schedule(errors=[FetchError("x", "http", "Offline")]),
    ):
        assert dispatch(["feed"]) == 1
        assert json.loads(capsys.readouterr().out)["errors"] == ["Offline"]
        assert dispatch(["live"]) == 1
        assert "Offline" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit requires macOS")
def test_native_feed_bridge(tmp_path: Path) -> None:
    """Exercise the signed binary when built locally or by macOS CI."""
    path = Path("dist/VCT.app/Contents/MacOS/VCT")
    if not path.exists():
        pytest.skip("Build the local menu companion with bash macos/build.sh")
    for hidden in (False, True):
        data = feed(SCHEDULE, ["YFP"], UTC, hidden, False)
        result = subprocess.run(
            [str(path), "--check-feed"],
            input=json.dumps(data),
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        )
        assert "1 live" in result.stdout and "★ YFP" in result.stdout
        assert ("1 : 0" in result.stdout) != hidden


def test_one_shot_dashboard_and_watch(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    """Piped output does not launch the interactive terminal."""
    with patch("valorant_matches.cli.dashboard.load_schedule", return_value=SCHEDULE):
        assert dispatch(["--hide-scores"]) == 0
        text = capsys.readouterr().out
        assert "MATCH CENTER" in text and "1 : 0" not in text
    with (
        patch(f"{MODULE}.load_schedule", return_value=SCHEDULE),
        patch(f"{MODULE}.remind") as notify,
        patch(f"{MODULE}.time.sleep", side_effect=KeyboardInterrupt),
    ):
        assert dispatch(["live", "--watch", "--notify", "--hide-scores"]) == 130
        assert notify.call_count == 1 and "1 : 0" not in capsys.readouterr().out


def test_single_day_no_target_uses_timezone(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    from valorant_matches.cli.app import parse_args, run
    from valorant_matches.output.formatter import Formatter

    with patch(f"{MODULE}.load_schedule", return_value=SCHEDULE) as fetch:
        assert (
            run(
                parse_args(["--today", "--timezone", "UTC", "--hide-scores"]),
                Formatter(),
            )
            == 0
        )
        assert fetch.call_args.args[1].view == "today"
        text = capsys.readouterr().out
        assert "1 : 0" not in text and "YFP" in text


def test_classic_team_filter_skips_pages_and_redacts(
    prefs: ConfigManager, capsys: pytest.CaptureFixture[str]
) -> None:
    from valorant_matches.cli.app import parse_args, run
    from valorant_matches.output.formatter import Formatter
    from valorant_matches.scraping.matches import ProcessedMatches
    from valorant_matches.scraping.runner import EventFetchResult

    fetched = EventFetchResult(total_links=1, processed=ProcessedMatches([MATCH]))
    with (
        patch("valorant_matches.cli.display.select_events", return_value=[EVENT]),
        patch(
            "valorant_matches.cli.display.fetch_event_data", return_value=fetched
        ) as get,
    ):
        assert (
            run(parse_args(["-r", "am", "--team", "YFP", "--hide-scores"]), Formatter())
            == 0
        )
        assert get.call_args.kwargs["team_filter"].team == "YFP"
        assert "1 : 0" not in capsys.readouterr().out
