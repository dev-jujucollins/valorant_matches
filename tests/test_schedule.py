"""Regression tests for the multi-event schedule and cold-start filtering."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import pytest
from bs4 import BeautifulSoup

from valorant_matches.cache import MatchCache
from valorant_matches.history import History
from valorant_matches.schedule import (
    Fixture,
    Query,
    Schedule,
    load_schedule,
    sections,
    standings,
)
from valorant_matches.scraping.client import (
    AsyncValorantClient,
    TeamFilter,
    process_matches_async,
)
from valorant_matches.scraping.discovery import DiscoveredEvent, EventDiscovery
from valorant_matches.scraping.http import HttpFetcher
from valorant_matches.scraping.matches import ListingRow, Match, build_match_from_soup

FIXTURES = Path(__file__).parent / "fixtures/vlr"
EVENT = DiscoveredEvent(
    "Valorant Champions 2026",
    "https://vlr.gg/event/matches/2766/valorant-champions-2026/",
    "2766",
    "valorant-champions-2026",
    "ongoing",
    "",
    "champions",
)
URL = "https://vlr.gg/789/fixture"
ROW = ListingRow(URL, "A", "B", "completed", "2 : 0", stage="Final")


def soup(name: str) -> BeautifulSoup:
    return BeautifulSoup(
        (FIXTURES / f"{name}.html").read_text(encoding="utf-8"), "lxml"
    )


def discovery(*events: DiscoveredEvent) -> Mock:
    source = Mock(is_stale=False, last_updated=123)
    source.discover_events.return_value = list(events)
    return source


def test_rolling_season_and_singular_america(tmp_path: Path) -> None:
    """December's next-season qualifiers are visible in the Americas schedule."""
    year = datetime.now().year
    index = BeautifulSoup(
        f"""
        <a href="/event/3180/vct-{year + 1}-america-kickoff-last-chance-qualifier"><div>VCT</div><div>upcoming</div><div class="mod-dates">Dec 17–18</div></a>
        <a href="/event/2682/vct-{year}-americas-kickoff">Kickoff</a>
        <a href="/event/888/vct-{year + 2}-emea-stage-1">Later</a>
    """,
        "lxml",
    )
    rolling = EventDiscovery(snapshot_dir=tmp_path)
    explicit = EventDiscovery(year, tmp_path)
    with patch.object(EventDiscovery, "_fetch", return_value=index):
        assert [e.event_id for e in rolling.get_events_by_region("am")] == [
            "2682",
            "3180",
        ]
        assert [e.event_id for e in explicit.discover_events()] == ["2682"]
        assert (
            EventDiscovery(year + 1, tmp_path).discover_events()[0].region == "americas"
        )
    with patch.object(EventDiscovery, "_fetch", side_effect=AssertionError):
        assert len(EventDiscovery(snapshot_dir=tmp_path).discover_events()) == 2
    assert rolling.snapshot_path != explicit.snapshot_path


async def test_one_sided_tbd_is_scheduled_and_refreshes(tmp_path: Path) -> None:
    """Remaining opponents are populated from the listing even on a hit."""
    row = ListingRow(URL, "YFP", "TBD", "upcoming", schedule="Dec 17")
    page = soup("upcoming")
    page.select(".wf-title-med")[1].string = "TBD"
    assert build_match_from_soup(page, URL).match is not None
    client = AsyncValorantClient(False)
    client.cache = MatchCache(tmp_path)
    with patch.object(HttpFetcher, "fetch", return_value=page) as get:
        first = await client.process_match(row)
        final = await client.process_match(replace(row, team2="ELEVATE"))
    assert first.match and first.match.team2 == "TBD" and first.match.starts_at
    assert final.cache_hit and final.match and final.match.team2 == "ELEVATE"
    assert get.await_count == 1


async def test_filters_skip_nonmatching_pages_but_check_unknown_links() -> None:
    """A row lacking details still goes through the fallback parser."""
    client = AsyncValorantClient(False)
    targets = [ROW, replace(ROW, url=URL + "2", team1="LOUD"), ListingRow(URL + "3")]
    with patch.object(HttpFetcher, "fetch", return_value=soup("completed")) as fetch:
        data = await process_matches_async(
            client, targets, team_filter=TeamFilter("lou")
        )
    assert fetch.await_count == 2
    assert data.skipped_count == 2
    assert [m.team1 for m in data.results] == ["LOUD"]


def test_filters_match_opposing_teams_in_both_orders() -> None:
    assert TeamFilter("a", opponent="b").accepts(ROW)
    assert TeamFilter("b", opponent="a").accepts(ROW)
    assert not TeamFilter("a", opponent="a").accepts(ROW)
    assert not TeamFilter(favorites=("Alpha",)).accepts(ROW)


@pytest.mark.parametrize(
    ("view", "expected"),
    [
        ("live", ["Alpha"]),
        ("results", ["LOUD", "Team Liquid"]),
        ("upcoming", ["Alpha"]),
        ("h2h", ["LOUD"]),
        ("team", ["Team Liquid"]),
        ("calendar", ["Alpha"]),
    ],
)
def test_schedule_reads_listing_first(view: str, expected: list[str]) -> None:
    listing = soup("event-listing")
    for a in listing.select("a:not(.match-item)"):
        a.decompose()
    teams = {
        "h2h": TeamFilter("vitality", opponent="LOUD"),
        "team": TeamFilter("rex"),
    }.get(view, TeamFilter())

    async def page(url: str) -> BeautifulSoup:
        if url == EVENT.url:
            return listing
        page = soup("completed")
        for ts in page.select("[data-utc-ts]"):
            ts["data-utc-ts"] = (
                "2026-10-18 06:00:00" if "loud" in url else "2026-09-24 06:00:00"
            )
        return page

    with patch.object(HttpFetcher, "fetch", side_effect=page) as get:
        schedule = load_schedule(
            discovery(EVENT), Query(view, cache=False, teams=teams)
        )
    assert not schedule.errors
    assert [f.match.team1 for f in schedule.fixtures] == expected
    assert get.await_count == 1 + len(expected)
    assert all(f.stage for f in schedule.fixtures)


def test_tournament_uses_rows_and_history(tmp_path: Path) -> None:
    event = replace(EVENT, status="completed")
    history = History(tmp_path)
    with (
        patch("valorant_matches.schedule.History", return_value=history),
        patch(
            "valorant_matches.scraping.client.MatchCache",
            return_value=MatchCache(tmp_path),
        ),
        patch.object(
            AsyncValorantClient, "fetch_event_listing", return_value=[ROW]
        ) as get,
        patch.object(HttpFetcher, "fetch", side_effect=AssertionError),
    ):
        table = load_schedule(discovery(event), Query("standings"))
        bracket = load_schedule(discovery(event), Query("bracket"))
        assert get.await_count == 1
        assert bracket.fixtures[0].stage == "Final"
        results = standings(table.fixtures)
        assert results[0][0] == "A" and results[0][1].wins == 1
        assert results[1][1].losses == 1 and results[1][1].maps_against == 2
        load_schedule(discovery(event), Query("standings", refresh=True))
        assert get.await_count == 2
    assert MatchCache(tmp_path).clear() == 1
    assert history.read(event.url) is None


def test_history_rejects_partial_and_corrupt_data(tmp_path: Path) -> None:
    history = History(tmp_path)
    history.save(URL, [replace(ROW, status="live")])
    assert not history.path.exists()
    history.save(URL, [ROW])
    assert history.read(URL) == [ROW]
    with patch("valorant_matches.history.time.time", return_value=10**10):
        assert history.read(URL) is None
    history.path.write_bytes(b"corrupt")
    assert history.read(URL) is None


def test_local_day_boundary_and_fallback_status() -> None:
    clock = datetime(2026, 1, 2, 2, tzinfo=UTC)

    class FixedTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return clock

    page = soup("upcoming")
    for ts in page.select("[data-utc-ts]"):
        ts["data-utc-ts"] = "2026-01-02T08:00:00+00:00"
    with (
        patch("valorant_matches.schedule.datetime", FixedTime),
        patch.object(
            AsyncValorantClient, "fetch_event_listing", return_value=[ListingRow(URL)]
        ),
        patch.object(HttpFetcher, "fetch", return_value=page),
    ):
        query = Query("today", zone=ZoneInfo("America/Los_Angeles"), cache=False)
        assert not load_schedule(discovery(EVENT), query).fixtures
        assert load_schedule(discovery(EVENT), replace(query, view="tomorrow")).fixtures
        assert load_schedule(discovery(EVENT), replace(query, zone=UTC)).fixtures
        assert not load_schedule(discovery(EVENT), replace(query, view="live")).fixtures


def test_selection_failures_distinguished_from_empty() -> None:
    assert load_schedule(discovery(), Query("today")).errors
    assert load_schedule(discovery(EVENT), Query("today", event_id="404")).errors
    with patch.object(
        HttpFetcher, "fetch", new_callable=AsyncMock, return_value=soup("malformed")
    ):
        assert not load_schedule(
            discovery(EVENT), Query("tomorrow", cache=False)
        ).errors
        assert load_schedule(
            discovery(replace(EVENT, status="completed")), Query("results", cache=False)
        ).errors


def test_sections_are_unique() -> None:
    now = datetime.now(UTC)
    match = Match(URL, "A", "B", "upcoming", starts_at=now)
    items = [
        Fixture(match, EVENT),
        Fixture(replace(match, team1="C", starts_at=now + timedelta(days=4)), EVENT),
    ]
    groups = sections(Schedule([EVENT], items), ["A"], UTC)
    assert groups["My teams"] == items[:1] and groups["Up next"] == items[1:]
    assert sum(map(len, groups.values())) == 2


def test_future_listing_cache_and_manual_refresh(tmp_path: Path) -> None:
    """Empty future listings expire quickly, and newly posted rows invalidate them."""
    future = replace(EVENT, status="upcoming")
    history = History(tmp_path)
    with (
        patch("valorant_matches.schedule.History", return_value=history),
        patch(
            "valorant_matches.scraping.client.MatchCache",
            return_value=MatchCache(tmp_path),
        ),
        patch.object(
            AsyncValorantClient, "fetch_event_listing", side_effect=[[], [ROW], [ROW]]
        ) as get,
    ):
        assert not load_schedule(discovery(future), Query("bracket")).fixtures
        assert not load_schedule(discovery(future), Query("bracket")).fixtures
        assert get.await_count == 1
        with patch("valorant_matches.history.time.time", return_value=10**10):
            assert history.read(future.url, future=True) is None
        assert load_schedule(discovery(future), Query("bracket", refresh=True)).fixtures
        assert load_schedule(discovery(future), Query("bracket")).fixtures
        assert get.await_count == 3


def test_dashboard_prioritizes_distant_favorites() -> None:
    rows = [
        ListingRow(
            URL, "YFP", "TBD", "upcoming", schedule="Sun, January 01, 2090 | 12:00 PM"
        ),
        ListingRow(
            URL + "2", "A", "B", "upcoming", schedule="Sun, January 01, 2090 | 12:00 PM"
        ),
    ]
    with (
        patch.object(AsyncValorantClient, "fetch_event_listing", return_value=rows),
        patch.object(HttpFetcher, "fetch", return_value=soup("upcoming")) as fetch,
    ):
        result = load_schedule(
            discovery(EVENT), Query("dashboard", cache=False, followed=("YFP",))
        )
    assert [f.match.team1 for f in result.fixtures] == ["YFP"]
    assert fetch.await_count == 1


def test_bracket_includes_unfilled_slots_without_page_fetches() -> None:
    slot = ListingRow(URL, "TBD", "TBD", "upcoming", stage="Grand Final")
    with (
        patch.object(AsyncValorantClient, "fetch_event_listing", return_value=[slot]),
        patch.object(HttpFetcher, "fetch", side_effect=AssertionError),
    ):
        assert (
            load_schedule(discovery(EVENT), Query("bracket", cache=False))
            .fixtures[0]
            .stage
            == "Grand Final"
        )
        assert not load_schedule(
            discovery(EVENT), Query("upcoming", cache=False)
        ).fixtures


def test_live_streams_reload_on_cache_hit(tmp_path: Path) -> None:
    row = ListingRow(URL, "YFP", "ELEVATE", "live", "1 : 1")
    cache = MatchCache(tmp_path)
    page = soup("live")
    stream = page.new_tag(
        "div",
        attrs={
            "class": "match-streams-btn",
            "data-stream-id": "valorant",
            "data-stream-type": "twitch",
        },
    )
    page.append(stream)
    with (
        patch("valorant_matches.scraping.client.MatchCache", return_value=cache),
        patch.object(AsyncValorantClient, "fetch_event_listing", return_value=[row]),
        patch.object(HttpFetcher, "fetch", return_value=page),
    ):
        cold = load_schedule(discovery(EVENT), Query("live"))
        stream["data-stream-id"] = "valorant_americas"
        warm = load_schedule(discovery(EVENT), Query("live"))
    assert cold.fixtures[0].streams == ("https://www.twitch.tv/valorant",)
    assert warm.fixtures[0].streams == ("https://www.twitch.tv/valorant_americas",)
    assert cold.fixtures[0].match == warm.fixtures[0].match


def test_selected_event_prefers_published_groups(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Preserve source ordering, group boundaries and safely hide all records."""
    from valorant_matches.output.companion import print_tournament
    from valorant_matches.output.formatter import Formatter

    page = BeautifulSoup(
        """
        <div class="wf-label">Group A</div>
        <table><thead><tr><th colspan="2">Seed</th><th>W</th><th>L</th><th>MAP</th></tr></thead>
        <tbody><tr><td>1</td><td><a href="/team/3/team"><span class="text-of">[A]</span></a></td>
        <td>2</td><td>0</td><td>4/0</td></tr></tbody></table>
        <table><tr><th>Prize</th></tr><tr><td>100</td></tr></table>
    """,
        "lxml",
    )
    with patch.object(HttpFetcher, "fetch", return_value=page) as get:
        schedule = load_schedule(
            discovery(EVENT), Query("standings", event_id=EVENT.event_id, cache=False)
        )
    assert get.await_count == 1 and "/event/2766/" in get.call_args.args[0]
    assert schedule.groups[0].rows == (("[A]", "2", "0", "4/0"),)
    print_tournament(schedule, Formatter(), bracket=False, hidden=False)
    assert "Group A" in capsys.readouterr().out
    assert not schedule.redacted().groups
    print_tournament(schedule, Formatter(), bracket=False, hidden=True)
    assert "4/0" not in capsys.readouterr().out


def test_published_record_column_on_group_stage_tab() -> None:
    """The playoff page links to standings, where W and L share one column."""
    path = "/event/2766/valorant-champions-2026/group-stage"
    overview = BeautifulSoup(
        f'<a href="https://example.org/group-stage">Other</a><a href="{path}">Group Stage</a>',
        "lxml",
    )
    group = BeautifulSoup(
        """<table class="wf-table mod-group">
        <thead><tr><th colspan="2" class="mod-title">Group Alpha</th>
        <th class="mod-record">Rec</th><th>MAP</th><th>RND</th><th>Δ</th></tr></thead>
        <tbody><tr><td></td><td><a href="/team/7386/mibr">
        <div class="event-group-team-name text-of"> MIBR
        <div class="event-group-team-region">Brazil</div></div></a>Spoiler hidden</td>
        <td class="mod-stat">3<span>–</span>2</td><td class="mod-stat">6<span>/</span>4</td>
        <td class="mod-stat">109/110</td><td class="mod-stat">-1</td></tr></tbody></table>""",
        "lxml",
    )
    with patch.object(HttpFetcher, "fetch", side_effect=[overview, group]) as get:
        schedule = load_schedule(discovery(EVENT), Query("standings", event_id="2766"))
    assert get.await_count == 2
    assert get.call_args.args[0] == f"https://vlr.gg{path}"
    (published,) = schedule.groups
    assert published.title == "Group Alpha"
    assert published.columns == ("Team", "REC", "MAP", "RND", "Δ")
    assert published.rows == (("MIBR", "3–2", "6/4", "109/110", "-1"),)
    assert not schedule.redacted().groups


def test_distant_fixtures_expire_and_nearby_matches_invalidate(tmp_path: Path) -> None:
    history = History(tmp_path)
    future = ListingRow(URL, "YFP", "TBD", "upcoming", countdown="2d 1h")
    with patch("valorant_matches.history.time.time", return_value=1000) as clock:
        history.save(URL, [future], future=True)
        clock.return_value = 1299
        assert history.read(URL, future=True) == [future]
        assert history.read(URL) is None
        clock.return_value = 1300
        assert history.read(URL, future=True) is None
        for eta in ("23h 10m", "5m", None):
            history.save(URL, [future], future=True)
            history.save(URL, [future, replace(future, countdown=eta)], future=True)
            assert history.read(URL, future=True) is None


@pytest.mark.parametrize("status", ["completed", "upcoming"])
async def test_cached_video_links_are_validated_and_scoped_to_status(
    status: str, tmp_path: Path
) -> None:
    cache = MatchCache(tmp_path)
    client = AsyncValorantClient(False)
    client.cache = cache
    row = ROW if status == "completed" else replace(ROW, status="upcoming", score=None)
    page = soup(status)
    url = "https://www.twitch.tv/valorant"
    page.append(page.new_tag("a", attrs={"data-stream-url": url}))
    with patch.object(HttpFetcher, "fetch", return_value=page) as fetch:
        await client.process_match(row)
        entry = cache.get(row.url)
        assert entry and entry["streams"] == [url]
        entry["streams"].extend(["https://evil.example/stream", 3])
        client.streams.clear()
        assert (await client.process_match(row)).cache_hit
        assert client.streams[row.url] == (url,)
        client.streams.clear()
        await client.process_match(replace(row, status="live"))
        assert row.url not in client.streams
        assert fetch.await_count == 1


@pytest.mark.parametrize(
    ("status", "dates", "now", "expected"),
    [
        ("upcoming", "Dec 17—18", "2026-12-13", "2026-12-17"),
        ("upcoming", "Jan 14—Feb 7", "2026-12-13", "2027-01-14"),
        ("completed", "Nov 20–Dec 6", "2027-01-01", "2026-12-06"),
        ("completed", "Dec 6—13", "2026-12-14", "2026-12-13"),
        ("completed", "Jan 1", "2026-12-31", "2027-01-01"),
        ("upcoming", "Dec 31", "2027-01-01", "2026-12-31"),
        ("ongoing", "Dec 17", "2026-12-13", None),
        ("upcoming", "TBD", "2026-12-13", None),
        ("upcoming", "Jan 32", "2026-12-13", None),
    ],
)
def test_event_bounds(status: str, dates: str, now: str, expected: str | None) -> None:
    event = replace(EVENT, status=status, dates=dates)
    bound = event.date_bound(datetime.fromisoformat(now).date())
    assert (bound.isoformat() if bound else None) == expected


def test_home_skips_older_events_only_after_enough_results() -> None:
    """A team filter may require older archives. Missing dates cannot be pruned."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return cls(2026, 12, 14, 12, tzinfo=UTC)

    def event(
        identifier: str, dates: str, status: str = "completed"
    ) -> DiscoveredEvent:
        return replace(
            EVENT, event_id=identifier, url=URL + identifier, dates=dates, status=status
        )

    archive = event("1", "Oct 9—11")
    recent = event("2", "Dec 1—12")
    latest = event("3", "Dec 6—13")
    undated = event("4", "", "upcoming")
    future = event("5", "Jan 11—31", "upcoming")
    source = discovery(archive, recent, latest, undated, future)
    rows = {
        latest.url: [replace(ROW, schedule="Sun, December 13, 2026 | 2:00 AM")],
        recent.url: [
            replace(ROW, url=URL + "r", schedule="Sat, December 12, 2026 | 2:00 AM")
        ],
        archive.url: [
            replace(
                ROW,
                url=URL + "a",
                team1="LOUD",
                schedule="Sun, October 11, 2026 | 10:00 AM",
            )
        ],
    }
    with (
        patch("valorant_matches.schedule.datetime", Clock),
        patch.object(
            AsyncValorantClient,
            "fetch_event_listing",
            side_effect=lambda url, slug: rows.get(url, []),
        ) as get,
        patch.object(HttpFetcher, "fetch", return_value=soup("completed")),
    ):
        q = Query("feed", limit=1, cache=False, zone=UTC)
        result = load_schedule(source, q)
        assert result.events == source.discover_events.return_value
        assert {call.args[0] for call in get.await_args_list} == {
            latest.url,
            recent.url,
            undated.url,
        }
        get.reset_mock()
        team = load_schedule(source, replace(q, teams=TeamFilter("LOUD")))
        assert [f.match.team1 for f in team.fixtures] == ["LOUD"]
        assert get.await_count == 5
        get.reset_mock()
        source.is_stale = True
        load_schedule(source, q)
        assert get.await_count == 5


def test_dashboard_orders_events_by_start_instead_of_id() -> None:
    from valorant_matches.output.companion import upcoming_events

    january = replace(EVENT, status="upcoming", dates="Jan 14—Feb 7", event_id="1")
    december = replace(EVENT, status="upcoming", dates="Dec 17—18", event_id="2")
    undated = replace(EVENT, status="upcoming", dates="TBD", event_id="3")
    schedule = Schedule(events=[EVENT, january, undated, december])
    with patch("valorant_matches.output.companion.datetime") as clock:
        clock.now.return_value = datetime(2026, 12, 13)
        assert upcoming_events(schedule) == [december, january, undated]
