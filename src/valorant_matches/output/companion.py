"""Shared terminal summaries and the native menu bar's structured feed."""

from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, tzinfo
from typing import Any

from rich.table import Column, Table
from rich.text import Text

from valorant_matches.config import BASE_URL
from valorant_matches.output.exporters import match_to_dict
from valorant_matches.output.formatter import Formatter
from valorant_matches.schedule import Fixture, Schedule, sections, standings
from valorant_matches.scraping.details import Details
from valorant_matches.scraping.discovery import DiscoveredEvent


def overview(event: DiscoveredEvent) -> str:
    """Return the official source bracket associated with a listing."""
    return f"{BASE_URL}/event/{event.event_id}/{event.slug}"


def upcoming_events(schedule: Schedule) -> list[DiscoveredEvent]:
    """Show the nearest upcoming tournaments first, then undated events."""
    today = datetime.now().date()
    return sorted(
        (e for e in schedule.events if e.status == "upcoming"),
        key=lambda event: event.date_bound(today) or date.max,
    )


def feed(
    schedule: Schedule,
    favorites: list[str],
    zone: tzinfo | None,
    hidden: bool,
    notifications: bool,
) -> dict[str, Any]:
    """Build a versioned menu payload, applying privacy at the boundary."""
    if hidden:
        schedule = schedule.redacted()
    return {
        "version": 1,
        "checked": datetime.now().astimezone().isoformat(timespec="seconds"),
        "stale": schedule.stale,
        "errors": [e.message for e in schedule.errors],
        "hideScores": hidden,
        "notifications": notifications,
        "favorites": favorites,
        "sections": [
            {
                "name": name,
                "matches": [
                    {
                        **match_to_dict(f.match, zone),
                        "event": f.event.name,
                        "stage": f.stage,
                        "streams": list(f.streams),
                    }
                    for f in items
                ],
            }
            for name, items in sections(schedule, favorites, zone).items()
        ],
        "events": [
            {"name": e.name, "dates": e.dates, "url": overview(e)}
            for e in upcoming_events(schedule)
        ],
    }


def print_details(
    details: Details, formatter: Formatter, zone: tzinfo | None, hidden: bool
) -> None:
    """Show available broadcasts, individual maps and combined player stats."""
    m = details.match
    formatter.print_match(replace(m, score=None) if hidden else m, zone)
    for url in details.streams:
        formatter.print(url, "link")
    if hidden:
        formatter.muted("Scores and player statistics hidden.")
        return
    for score in details.maps:
        formatter.print(score, "primary")
    if details.players:
        table = Table("Player", "Team", "ACS", "K", "D", "A", box=None, padding=(0, 2))
        for p in details.players:
            table.add_row(
                *(
                    Text(value)
                    for value in (p.name, p.team, p.acs, p.kills, p.deaths, p.assists)
                )
            )
        formatter.console.print(table)
    elif not details.maps:
        formatter.muted("No map or player statistics available yet.")


def print_tournament(
    schedule: Schedule, formatter: Formatter, bracket: bool, hidden: bool
) -> None:
    """Render round-by-round fixtures or separate tournament records."""
    if not bracket and not hidden and schedule.groups:
        formatter.info(schedule.events[0].name, bold=True)
        formatter.print(overview(schedule.events[0]), "link")
        for group in schedule.groups:
            table = Table(
                *(Column(Text(col)) for col in group.columns),
                title=Text(group.title),
                box=None,
                padding=(0, 1),
            )
            for row in group.rows:
                table.add_row(*(Text(value) for value in row))
            formatter.console.print(table)
        return
    if hidden and not bracket:
        formatter.muted("Standings hidden. Use --no-hide-scores to reveal records.")
        return
    by_event: dict[str, list[Fixture]] = defaultdict(list)
    for f in schedule.fixtures:
        by_event[f.event.event_id].append(f)
    if not by_event:
        for event in schedule.events:
            formatter.print(overview(event), "link")
        formatter.muted("No matches posted for this selection.")
    for items in by_event.values():
        event = items[0].event
        formatter.info(event.name, bold=True)
        formatter.print(overview(event), "link")
        if bracket:
            rounds: dict[str, list[Fixture]] = defaultdict(list)
            for item in items:
                rounds[item.stage or "Matches"].append(item)
            for label, group in rounds.items():
                formatter.print(label, "primary", True)
                for item in group:
                    m = item.match
                    score = m.score if m.score and not hidden else "vs"
                    formatter.print(
                        f"  {m.team1}  {score}  {m.team2}   ·   {m.status}   #{item.identifier}"
                    )
        else:
            table = Table(
                "Team", "Series W–L", "Maps W–L", "Diff", box=None, padding=(0, 2)
            )
            for team, r in standings(items):
                table.add_row(
                    Text(team),
                    f"{r.wins}–{r.losses}",
                    f"{r.maps_for}–{r.maps_against}",
                    f"{r.maps_for - r.maps_against:+d}",
                )
            formatter.console.print(table)
            formatter.muted(
                "Event totals from completed series. Official tiebreaks and group records may differ."
            )
        formatter.blank()
