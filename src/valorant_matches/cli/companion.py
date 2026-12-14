"""The short vct command and shared schedule workflows."""

import argparse
import json
import logging.config
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from valorant_matches.cli.app import REGION_CHOICES, parse_args, run
from valorant_matches.cli.display import prepare_matches, print_error_summary
from valorant_matches.cli.options import RunOptions
from valorant_matches.config import APP_DIR, build_logging_config
from valorant_matches.notifications import remind
from valorant_matches.output.calendar import calendar_text
from valorant_matches.output.companion import feed, print_details, print_tournament
from valorant_matches.output.exporters import export_matches
from valorant_matches.output.formatter import Formatter
from valorant_matches.profile import UserProfile, config_manager
from valorant_matches.schedule import TABLES, Query, Schedule, load_schedule, standings
from valorant_matches.scraping.client import TeamFilter
from valorant_matches.scraping.details import load_details
from valorant_matches.scraping.discovery import EventDiscovery

COMMANDS = (
    "dashboard",
    "live",
    "today",
    "tomorrow",
    "upcoming",
    "results",
    "team",
    "follow",
    "unfollow",
    "favorites",
    "standings",
    "bracket",
    "h2h",
    "match",
    "stats",
    "calendar",
    "feed",
)


def parser() -> argparse.ArgumentParser:
    """Construct the short command interface."""
    p = argparse.ArgumentParser(
        prog="vct",
        description="VCT schedules, broadcasts and results in your timezone.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples
  vct                             Live dashboard (q to quit)
  vct follow "Paper Rex"          Save a team across tournaments
  vct today --hide-scores         Spoiler-free schedule
  vct team LOUD                   Schedule and recent history
  vct h2h LOUD Sentinels          Head-to-head series
  vct standings -r americas       Event records
  vct bracket --event 2766        Fixtures by round
  vct match 753455                Streams, map scores and player stats
  vct calendar --favorites -o my.ics
  vct config set notifications true
  vct --list-regions              Find event IDs
  valorant-matches                Classic event browser""",
    )
    p.add_argument("command", nargs="?", choices=COMMANDS, default="dashboard")
    p.add_argument("names", nargs="*", metavar="TEAM_OR_ID")
    target = p.add_mutually_exclusive_group()
    target.add_argument("-r", "--region", choices=REGION_CHOICES)
    target.add_argument("--event", help="Tournament ID")
    p.add_argument("--season", type=int, help="Limit discovery to this season")
    p.add_argument("--team", help="Partial team name")
    p.add_argument("--favorites", action="store_true", help="Limit to followed teams")
    p.add_argument("--timezone", help="IANA timezone, defaults to local")
    p.add_argument("--hide-scores", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument(
        "--notify",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Alert 15 minutes before a followed team plays",
    )
    p.add_argument("--cache", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument(
        "--refresh", action="store_true", help="Reload event and history listings"
    )
    p.add_argument("--watch", action="store_true", help="Repeat until interrupted")
    p.add_argument(
        "--interval", type=int, default=60, help="Refresh delay in seconds (minimum 10)"
    )
    p.add_argument("--limit", type=int, default=10, help="Number of recent results")
    p.add_argument("--export", choices=["json", "csv"])
    p.add_argument("-o", "--output", help="Export path or - for stdout")
    p.add_argument("--compact", action=argparse.BooleanOptionalAction, default=None)
    return p


def _options(args: argparse.Namespace, profile: UserProfile) -> RunOptions:
    """Explicit vct commands span regions unless narrowed by the caller."""
    return RunOptions(
        region=args.region,
        event_id=args.event,
        team=args.team,
        favorite_teams=list(profile.favorite_teams),
        favorites_only=args.favorites or args.command == "favorites",
        cache_enabled=profile.cache_enabled if args.cache is None else args.cache,
        compact=profile.compact_mode if args.compact is None else args.compact,
        hide_scores=profile.hide_scores
        if args.hide_scores is None
        else args.hide_scores,
        notify=profile.notifications if args.notify is None else args.notify,
        timezone=args.timezone,
        watch=args.watch,
        interval=args.interval,
        refresh=args.refresh,
        export=args.export,
        output=args.output,
    )


def _show(command: str, schedule: Schedule, opts: RunOptions, out: Formatter) -> int:
    """Emit one snapshot, retaining partial failures in the exit status."""
    code = int(bool(schedule.errors))
    if command == "feed":
        print(
            json.dumps(
                feed(
                    schedule,
                    opts.favorite_teams,
                    opts.zone,
                    opts.hide_scores,
                    opts.notify,
                )
            )
        )
        return code
    if schedule.stale:
        stamp = (
            datetime.fromtimestamp(schedule.updated_at).astimezone().isoformat()
            if schedule.updated_at
            else "unknown"
        )
        out.warning(f"Using saved event list from {stamp}.")
    print_error_summary(out, schedule.errors)
    if not schedule.events and code:
        return code
    if opts.hide_scores:
        schedule = schedule.redacted()
    if command in TABLES:
        print_tournament(schedule, out, command == "bracket", opts.hide_scores)
    elif command == "calendar":
        payload = calendar_text(schedule.fixtures)
        if not opts.output or opts.output == "-":
            sys.stdout.buffer.write(payload.encode())
        else:
            Path(opts.output).write_bytes(payload.encode())
            out.success(
                f"Wrote {payload.count('BEGIN:VEVENT')} matches to {opts.output}"
            )
        unknown = sum(f.match.starts_at is None for f in schedule.fixtures)
        if unknown:
            out.muted(f"Skipped {unknown} with no confirmed time.")
    else:
        matches = [f.match for f in schedule.fixtures]
        if opts.view_mode != "all":
            matches = [
                m
                for m in matches
                if m.status
                == ("upcoming" if opts.view_mode == "upcoming" else "completed")
            ]
        matches = prepare_matches(matches, zone=opts.zone, sort_by=opts.sort_by)
        if opts.export:
            path = opts.output or f"matches.{opts.export}"
            count = export_matches(matches, opts.export, path, opts.zone)
            out.success(f"Exported {count} matches to {path}")
            return code
        if not matches:
            out.muted(
                "No matching fixtures."
                if not code
                else "No usable matches. Check the errors above."
            )
        index = {f.match.url: f for f in schedule.fixtures}
        if command == "h2h" and matches and not opts.hide_scores:
            for name, record in standings([index[m.url] for m in matches]):
                out.info(f"{name}   {record.wins}W   {record.losses}L")
        for match in matches:
            f = index[match.url]
            out.muted(f"#{f.identifier}  ·  {f.event.name}  {f.stage}")
            out.print_match(match, opts.zone, opts.compact)
            for url in f.streams:
                out.print(url, "link")
    return code


def run_query(
    command: str,
    opts: RunOptions,
    discovery: EventDiscovery,
    out: Formatter,
    *,
    opponent: str | None = None,
    limit: int = 10,
) -> int:
    """Use the same query for interactive, one-shot and background consumers."""
    teams = TeamFilter(
        opts.team, tuple(opts.favorite_teams) if opts.favorites_only else (), opponent
    )
    q = Query(
        command,
        opts.region,
        opts.event_id,
        teams,
        opts.zone,
        opts.cache_enabled,
        opts.refresh,
        limit,
        tuple(opts.favorite_teams),
    )
    out.set_favorite_teams(opts.favorite_teams)
    if command == "dashboard":
        from valorant_matches.cli.dashboard import run_dashboard

        return run_dashboard(discovery, q, opts, out)
    try:
        while True:
            schedule = load_schedule(discovery, q)
            if opts.notify:
                remind([f.match for f in schedule.fixtures], opts.favorite_teams)
            if opts.watch and out.console.is_terminal:
                out.console.clear()
            code = _show(command, schedule, opts, out)
            if not opts.watch:
                return code
            out.muted(f"Next update in {opts.interval}s · Ctrl+C to quit")
            time.sleep(opts.interval)
            q = replace(q, refresh=False)
    except OSError as exc:
        out.error(f"Could not write output: {exc}")
        return 1
    except KeyboardInterrupt:
        return 130


def dispatch(argv: list[str]) -> int:
    """Resolve saved preferences and validate positional commands."""
    if argv and argv[0] in {
        "config",
        "completion",
        "--doctor",
        "--list-regions",
        "--clear-cache",
        "--quickstart",
    }:
        return run(parse_args(argv), Formatter())
    p = parser()
    args = p.parse_intermixed_args(argv)
    cmd = args.command
    names = [n.strip() for n in args.names]
    if any(not n for n in names):
        p.error("A name cannot be empty")
    if cmd in {"follow", "unfollow", "team"}:
        if not names or args.team:
            p.error(f"vct {cmd} requires a team name")
        args.team = " ".join(names)
    elif cmd == "h2h":
        if len(names) != 2 or args.team:
            p.error("vct h2h requires two team names")
        args.team = names[0]
    elif cmd in {"match", "stats"}:
        if len(names) != 1 or not names[0].isascii() or not names[0].isdigit():
            p.error("Supply a numeric match ID")
    elif names:
        p.error(f"Unexpected arguments for {cmd}")
    if args.event and not args.event.isdigit():
        p.error("--event expects a numeric event ID")
    if args.season is not None and not 2020 <= args.season <= 2100:
        p.error("--season must be between 2020 and 2100")
    if args.limit < 1 or args.interval < 10:
        p.error("Use --limit >= 1 and --interval >= 10")
    if args.timezone:
        try:
            ZoneInfo(args.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            p.error(f"Unknown timezone: {args.timezone}")
    if args.export and (
        cmd
        in TABLES
        | {"feed", "calendar", "dashboard", "match", "stats", "follow", "unfollow"}
        or args.watch
    ):
        p.error("Export a single match list, for example vct today --export json")
    if args.output and cmd != "calendar" and not args.export:
        p.error("--output requires --export or calendar")
    if args.watch and cmd in {
        "feed",
        "calendar",
        "match",
        "stats",
        "follow",
        "unfollow",
    }:
        p.error(f"Watch is unavailable for {cmd}")
    opts = _options(args, config_manager.load())
    out = Formatter(
        stderr=bool(args.export and args.output == "-") or cmd in {"feed", "calendar"}
    )
    if cmd in {"follow", "unfollow"}:
        return run(
            parse_args(
                [
                    "config",
                    "favorite",
                    "add" if cmd == "follow" else "remove",
                    args.team,
                ]
            ),
            out,
        )
    if opts.favorites_only and not opts.favorite_teams:
        out.warning("No teams followed. Try vct follow Sentinels.")
        return 2
    if cmd in {"match", "stats"}:
        details = load_details(names[0])
        if not details:
            out.error(f"Could not read match {names[0]}.")
            return 1
        print_details(details, out, opts.zone, opts.hide_scores)
        return 0
    return run_query(
        cmd,
        opts,
        EventDiscovery(season=args.season),
        out,
        opponent=names[1] if cmd == "h2h" else None,
        limit=args.limit,
    )


def main() -> None:
    """Run the vct entry point."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    logging.config.dictConfig(build_logging_config())
    sys.exit(dispatch(sys.argv[1:]))


if __name__ == "__main__":
    main()
