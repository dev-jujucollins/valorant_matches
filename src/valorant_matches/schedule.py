"""Shared schedule queries for the terminal, exports and macOS companion."""

import asyncio
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta, tzinfo

from valorant_matches.history import History
from valorant_matches.scraping.client import (
    AsyncValorantClient,
    TeamFilter,
    process_matches_async,
)
from valorant_matches.scraping.details import GroupTable, parse_standings
from valorant_matches.scraping.discovery import (
    VCT_EVENTS_URL,
    DiscoveredEvent,
    EventDiscovery,
    canonical_region,
)
from valorant_matches.scraping.matches import FetchError, ListingRow, Match

HOME = {"dashboard", "feed"}
HOME_RESULTS = 5
TABLES = {"standings", "bracket"}
REQUIRED_STATUS = {
    "live": "live",
    "results": "completed",
    "h2h": "completed",
    "calendar": "upcoming",
    "upcoming": "upcoming",
    "standings": "completed",
}


@dataclass(frozen=True)
class Query:
    """A presentation-independent request for a set of fixtures."""

    view: str
    region: str | None = None
    event_id: str | None = None
    teams: TeamFilter = TeamFilter()
    zone: tzinfo | None = None
    cache: bool = True
    refresh: bool = False
    limit: int = 10
    followed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Fixture:
    """A match with enough context to identify its tournament and round."""

    match: Match
    event: DiscoveredEvent
    stage: str = ""
    streams: tuple[str, ...] = ()

    @property
    def identifier(self) -> str:
        """Stable VLR identifier independent of a changing team slug."""
        return self.match.url.split("/")[3]

    def redacted(self) -> "Fixture":
        """Remove the score before any display or serialization."""
        return replace(self, match=replace(self.match, score=None))


@dataclass
class Schedule:
    """Partial results stay usable and carry source failures."""

    events: list[DiscoveredEvent] = field(default_factory=list)
    fixtures: list[Fixture] = field(default_factory=list)
    errors: list[FetchError] = field(default_factory=list)
    stale: bool = False
    updated_at: float | None = None
    groups: list[GroupTable] = field(default_factory=list)

    def redacted(self) -> "Schedule":
        """Return a spoiler-free copy without changing cached values."""
        return replace(self, fixtures=[f.redacted() for f in self.fixtures], groups=[])


def _listed_date(row: ListingRow) -> date | None:
    """Only use unambiguous listing dates to reduce the candidate pool."""
    label = row.schedule.partition("|")[0].strip()
    for fmt in ("%a, %B %d, %Y", "%a, %b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(label, fmt).date()
        except ValueError:
            continue
    return None


def _eligible(row: ListingRow, q: Query, day: date) -> bool:
    """Prune obvious mismatches. Leave a margin for the viewer's timezone."""
    if not row.has_details:
        return True
    if not q.teams.accepts(row) or (row.is_tbd and q.view != "bracket"):
        return False
    if q.view in REQUIRED_STATUS and row.status != REQUIRED_STATUS[q.view]:
        return False
    if q.view in HOME | {"today", "tomorrow"} and row.status != "live":
        listed = _listed_date(row)
        if listed and (q.view not in HOME or row.status == "upcoming"):
            if q.view in HOME:
                return (
                    listed <= day + timedelta(days=15)
                    or bool(q.teams.team or q.teams.favorites)
                    or bool(
                        q.followed and TeamFilter(favorites=q.followed).accepts(row)
                    )
                )
            return abs((listed - day).days) <= 2
    return True


def _cutoff(rows: list[ListingRow], limit: int) -> date | None:
    """Keep adjacent dates together until exact starts are known."""
    days = sorted(
        (day for r in rows if r.status == "completed" and (day := _listed_date(r))),
        reverse=True,
    )
    return days[limit - 1] - timedelta(days=1) if len(days) >= limit else None


def _recent(rows: list[ListingRow], limit: int) -> list[ListingRow]:
    """Always keep rows whose date or status is uncertain."""
    cutoff = _cutoff(rows, limit)
    if not cutoff:
        return rows
    dated = {r.url: _listed_date(r) for r in rows if r.status == "completed"}
    return [r for r in rows if (dated.get(r.url) or date.max) >= cutoff]


def _listing_batches(
    schedule: Schedule, q: Query, day: date
) -> list[tuple[date | None, list[DiscoveredEvent]]]:
    """Check current events first and defer older archives for limited views."""
    first: list[DiscoveredEvent] = []
    archives: list[tuple[date, DiscoveredEvent]] = []
    today = day - timedelta(days=int(q.view == "tomorrow"))
    for event in schedule.events:
        if event.status == "completed" and q.view in {
            "live",
            "upcoming",
            "tomorrow",
            "calendar",
        }:
            continue
        if event.status == "upcoming" and q.view in {"results", "h2h", "standings"}:
            continue
        bound = None if schedule.stale or q.event_id else event.date_bound(today)
        if bound and event.status == "completed":
            if q.view in HOME | {"results"}:
                archives.append((bound, event))
                continue
            if q.view == "today" and bound < day - timedelta(days=2):
                continue
        if bound and event.status == "upcoming":
            if q.view in {"today", "tomorrow", "live"} and bound > day + timedelta(
                days=2
            ):
                continue
            if (
                q.view in HOME
                and not (q.followed or q.teams.team or q.teams.favorites)
                and bound > day + timedelta(days=17)
            ):
                continue
        first.append(event)

    # Include the two most recently finished events in the initial request.
    # Grow later batches for sparse team searches without serializing the season.
    archives.sort(key=lambda pair: pair[0], reverse=True)
    first.extend(event for _, event in archives[:2])
    batches: list[tuple[date | None, list[DiscoveredEvent]]] = [(None, first)]
    offset = 2
    while offset < len(archives):
        batch = archives[offset : 2 * offset]
        batches.append((batch[0][0], [event for _, event in batch]))
        offset *= 2
    return batches


def _order(f: Fixture) -> datetime:
    return f.match.starts_at or datetime.min.replace(tzinfo=UTC)


def _finalize(fixtures: list[Fixture], q: Query, day: date) -> list[Fixture]:
    """Apply precise local dates and status checks even to fallback match pages."""
    wanted = REQUIRED_STATUS.get(q.view)
    items = [
        f
        for f in fixtures
        if (not wanted or f.match.status == wanted) and q.teams.accepts(f.match)
    ]
    if q.view in {"today", "tomorrow"}:
        items = [
            f
            for f in items
            if f.match.starts_at and f.match.starts_at.astimezone(q.zone).date() == day
        ]
    if q.view in TABLES:
        return items
    if q.view == "results":
        return sorted(items, key=_order, reverse=True)[: q.limit]
    return sorted(items, key=lambda f: (f.match.starts_at is None, _order(f)))


async def _load(schedule: Schedule, q: Query, day: date) -> None:
    """Share one session, rate limiter and circuit breaker across all events."""
    history = History()
    async with AsyncValorantClient(cache_enabled=q.cache) as client:

        async def listing(event: DiscoveredEvent) -> list[ListingRow]:
            archive = q.cache and event.status in {"completed", "upcoming"}
            future = event.status == "upcoming"
            if archive and not q.refresh:
                cached = history.read(event.url, future=future)
                if cached is not None:
                    return cached
            rows = await client.fetch_event_listing(event.url, event.slug)
            if archive and event.url not in client.http.errors:
                history.save(event.url, rows, future=future)
            if not rows:
                if error := client.http.errors.get(event.url):
                    schedule.errors.append(error)
                elif event.status == "completed":
                    schedule.errors.append(
                        FetchError(
                            event.url,
                            "parse",
                            "Completed event has no readable match links",
                        )
                    )
            return rows

        events = schedule.events
        if q.view == "standings" and q.event_id and q.teams == TeamFilter():
            # An individual event may publish separate groups and tiebreak order.
            # The matches listing remains the fallback for knockout-only events.
            overview = events[0].url.replace("/event/matches/", "/event/", 1)
            page = await client.http.fetch(overview)
            if page:
                schedule.groups = parse_standings(page)
                # Once playoffs start, VLR moves groups to a separate tab.
                # Only follow a known path for this same tournament.
                group_path = f"/event/{events[0].event_id}/{events[0].slug}/group-stage"
                if not schedule.groups and page.find("a", href=group_path):
                    groups = await client.http.fetch(
                        overview.rstrip("/") + "/group-stage"
                    )
                    if groups:
                        schedule.groups = parse_standings(groups)
                if schedule.groups:
                    return
        limit = min(q.limit, HOME_RESULTS) if q.view in HOME else q.limit
        by_url: dict[str, tuple[DiscoveredEvent, ListingRow]] = {}
        for newest_end, batch_events in _listing_batches(schedule, q, day):
            if newest_end:
                cutoff = _cutoff([r for _, r in by_url.values()], limit)
                if cutoff and newest_end + timedelta(days=1) < cutoff:
                    break
            pages = await asyncio.gather(*(listing(event) for event in batch_events))
            for event, rows in zip(batch_events, pages, strict=True):
                for row in rows:
                    if _eligible(row, q, day):
                        by_url.setdefault(row.url, (event, row))
        targets = [r for _, r in by_url.values()]
        if q.view in HOME | {"results"}:
            targets = _recent(targets, limit)
        pending: list[ListingRow] = []
        for row in targets:
            if (
                q.view in TABLES
                and row.team1
                and row.team2
                and row.status
                and (row.status != "completed" or row.score)
            ):
                match = Match(
                    row.url, row.team1, row.team2, row.status, row.score, row.countdown
                )
                schedule.fixtures.append(Fixture(match, by_url[row.url][0], row.stage))
            else:
                pending.append(row)
        batch = await process_matches_async(client, pending, team_filter=q.teams)
        schedule.errors.extend(batch.errors)
        for match in batch.results:
            event, row = by_url[match.url]
            schedule.fixtures.append(
                Fixture(match, event, row.stage, client.streams.get(match.url, ()))
            )
        if q.view in TABLES:
            positions = {url: i for i, url in enumerate(by_url)}
            schedule.fixtures.sort(key=lambda f: positions[f.match.url])
        schedule.fixtures = _finalize(schedule.fixtures, q, day)
        if q.view in HOME | {"live", "today", "team", "favorites"}:
            # Cached start times do not imply cached broadcasters are still valid.
            for i, fixture in enumerate(schedule.fixtures):
                if (
                    fixture.match.status == "live"
                    and fixture.match.url not in client.streams
                ):
                    streams = await client.fetch_streams(fixture.match.url)
                    schedule.fixtures[i] = replace(fixture, streams=streams)


def load_schedule(discovery: EventDiscovery, q: Query) -> Schedule:
    """Discover events once, then load only relevant match pages."""
    events = discovery.discover_events(force_refresh=q.refresh)
    schedule = Schedule(stale=discovery.is_stale, updated_at=discovery.last_updated)
    schedule.events = [
        e
        for e in events
        if (not q.region or e.region == canonical_region(q.region))
        and (not q.event_id or e.event_id == q.event_id)
    ]
    if not schedule.events:
        message = (
            "Could not discover VCT events"
            if not events
            else "No event matches this selection"
        )
        schedule.errors.append(FetchError(VCT_EVENTS_URL, "discovery", message))
        return schedule
    day = datetime.now().astimezone(q.zone).date() + timedelta(
        days=int(q.view == "tomorrow")
    )
    asyncio.run(_load(schedule, q, day))
    return schedule


def sections(
    schedule: Schedule, favorites: list[str], zone: tzinfo | None
) -> dict[str, list[Fixture]]:
    """Build home sections in priority order, with no duplicate matches."""
    day = datetime.now().astimezone(zone).date()
    groups: dict[str, list[Fixture]] = {
        "Live now": [],
        "My teams": [],
        "Today": [],
        "Up next": [],
        "Recent results": [],
    }
    saved = TeamFilter(favorites=tuple(favorites))
    for item in schedule.fixtures:
        m = item.match
        if m.status == "live":
            group = "Live now"
        elif m.status == "completed":
            group = "Recent results"
        elif favorites and saved.accepts(m):
            group = "My teams"
        elif m.starts_at and m.starts_at.astimezone(zone).date() == day:
            group = "Today"
        else:
            group = "Up next"
        groups[group].append(item)
    groups["Recent results"] = sorted(
        groups["Recent results"], key=_order, reverse=True
    )[:HOME_RESULTS]
    return groups


@dataclass
class Record:
    """Series and map totals within one tournament."""

    wins: int = 0
    losses: int = 0
    maps_for: int = 0
    maps_against: int = 0


def standings(fixtures: list[Fixture]) -> list[tuple[str, Record]]:
    """Compute observed records without claiming official tiebreaks."""
    records: dict[str, Record] = defaultdict(Record)
    for f in fixtures:
        m = f.match
        scores = re.fullmatch(r"\s*(\d+)\s*[:-]\s*(\d+)\s*", m.score or "")
        if m.status != "completed" or not scores or "TBD" in (m.team1, m.team2):
            continue
        a, b = map(int, scores.groups())
        for team, won, lost in [(m.team1, a, b), (m.team2, b, a)]:
            record = records[team]
            record.wins += int(won > lost)
            record.losses += int(won < lost)
            record.maps_for += won
            record.maps_against += lost
    return sorted(
        records.items(),
        key=lambda pair: (
            -pair[1].wins,
            pair[1].losses,
            pair[1].maps_against - pair[1].maps_for,
            pair[0].casefold(),
        ),
    )
