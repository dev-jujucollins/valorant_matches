"""On-demand match information, kept separate from the schedule cache."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from valorant_matches.config import BASE_URL
from valorant_matches.scraping.http import fetch_page
from valorant_matches.scraping.matches import Match, build_match_from_soup


@dataclass(frozen=True)
class Player:
    """Combined statistics from the match overview."""

    name: str
    team: str
    acs: str
    kills: str
    deaths: str
    assists: str


@dataclass(frozen=True)
class Details:
    """The current streams, map scores and combined player leaderboard."""

    match: Match
    streams: tuple[str, ...] = ()
    maps: tuple[str, ...] = ()
    players: tuple[Player, ...] = ()


def is_video_url(url: str) -> bool:
    """Validate links from either VLR or the local cache before opening them."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and bool(parts.path.strip("/"))
        and parts.netloc.lower()
        in {
            "www.twitch.tv",
            "twitch.tv",
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "youtu.be",
            "www.youtube-nocookie.com",
        }
    )


def stream_links(soup: Tag) -> tuple[str, ...]:
    """Only expose direct HTTPS video links inside VLR's broadcast area."""
    urls: dict[str, None] = {}
    for link in soup.select(
        ".match-streams a, a.match-streams-btn, .match-streams-btn, "
        ".match-streams-list a, .match-streams-container a, [data-stream-url]"
    ):
        provider = str(link.get("data-stream-type", "")).lower()
        stream_id = str(link.get("data-stream-id", ""))
        direct = ""
        if re.fullmatch(r"[A-Za-z0-9_-]+", stream_id):
            if provider == "twitch":
                direct = f"https://www.twitch.tv/{stream_id}"
            elif provider == "youtube":
                direct = f"https://www.youtube.com/watch?v={stream_id}"
        raw = str(
            link.get("data-stream-url")
            or direct
            or link.get("href")
            or link.get("data-url")
            or ""
        )
        try:
            url = urljoin(BASE_URL, raw.strip())
        except ValueError:
            continue
        if is_video_url(url):
            urls[url] = None
    return tuple(urls)


def match_links(soup: BeautifulSoup, match: Match) -> tuple[str, ...]:
    """Prefer actual replays over a long list of offline co-streamers."""
    if (
        match.status == "completed"
        and (vods := soup.select_one(".sm-pane-vods"))
        and (links := stream_links(vods))
    ):
        return links
    return stream_links(soup)


def _text(root: Tag, selector: str) -> str:
    node = root.select_one(selector)
    return node.get_text(" ", strip=True) if node else ""


def _players(soup: BeautifulSoup) -> tuple[Player, ...]:
    """Use column headings when present, ignoring split attack/defense numbers."""
    overview = soup.select_one('.vm-stats-game[data-game-id="all"]')
    if not overview:
        # A map scorecard must never be presented as series totals.
        if soup.select_one(".vm-stats-game[data-game-id]"):
            return ()
        overview = soup
    players: list[Player] = []
    for row in overview.select(".ovw-table .ovw-row"):
        name = _text(row, ".ovw-player-name")
        if not name:
            continue
        stats = [
            _text(row, f'[data-col="{key}"] .mod-both')
            for key in ("acs", "kills", "deaths", "assists")
        ]
        if any(stats):
            players.append(
                Player(name, _text(row, ".ovw-player-tag"), *(s or "–" for s in stats))
            )
    if players:
        return tuple(players)

    # Older matches use a regular HTML table.
    for table in overview.select(
        "table.wf-table-inset.mod-overview, table.mod-overview"
    ):
        columns = [
            th.get_text(strip=True).upper()
            for th in table.select("thead tr:first-child th")
        ]
        for row in table.select("tbody tr"):
            name = _text(
                row,
                ".mod-player .text-of, .mod-player .ge-text-light, a[href^='/player/'] .text-of",
            )
            if not name:
                continue
            cells = row.select("td")
            values: dict[str, str] = {}
            for i, key in enumerate(columns):
                if key in ("ACS", "K", "D", "A") and i < len(cells):
                    values[key] = _text(cells[i], ".mod-both") or cells[i].get_text(
                        strip=True
                    )
            if not values:
                # VLR's overview normally starts with player, agent, rating and ACS.
                stats = [
                    _text(cell, ".mod-both") or cell.get_text(strip=True)
                    for cell in row.select("td.mod-stat")
                ]
                if len(stats) >= 5:
                    values = dict(zip(("ACS", "K", "D", "A"), stats[1:5], strict=True))
            if values:
                players.append(
                    Player(
                        name,
                        _text(row, ".mod-player .ge-text-light, .mod-player .team"),
                        *(values.get(k) or "–" for k in ("ACS", "K", "D", "A")),
                    )
                )
        if len(players) >= 10:
            break
    return tuple(players)


def parse_details(soup: BeautifulSoup, url: str) -> Details | None:
    """Extract the match and optional sections without requiring any one layout."""
    match = build_match_from_soup(soup, url).match
    if not match:
        return None
    maps: list[str] = []
    for header in soup.select(".vm-stats-game-header, .vm-stats-game .game-header"):
        name = _text(header, ".map div, .map-name") or _text(header, ".map")
        name = re.split(r"\s+(?:PICK|BAN)\b", name, flags=re.I)[0]
        scores = [node.get_text(strip=True) for node in header.select(".score")]
        if (
            name
            and name != "TBD"
            and len(scores) == 2
            and all(s.isdigit() for s in scores)
        ):
            maps.append(f"{name}  {scores[0]} – {scores[1]}")
    return Details(match, match_links(soup, match), tuple(maps), _players(soup))


def load_details(match_id: str) -> Details | None:
    """Refresh a match on demand, since streams and stats change during play."""
    if not match_id.isascii() or not match_id.isdigit():
        raise ValueError("Expected a numeric match ID")
    url = f"{BASE_URL}/{match_id}/"
    soup = fetch_page(url)
    return parse_details(soup, url) if soup else None


@dataclass(frozen=True)
class GroupTable:
    """Published team order and column labels, scoped to one tournament group."""

    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


def parse_standings(soup: BeautifulSoup) -> list[GroupTable]:
    """Recognize published W/L tables, leaving non-league formats to series totals."""
    result: list[GroupTable] = []
    for table in soup.select("table"):
        headers = [
            c.get_text(" ", strip=True).upper()
            for c in table.select("thead tr:last-child th")
        ]
        if not headers:
            headers = [
                c.get_text(" ", strip=True).upper()
                for c in table.select("tr:first-child th")
            ]
        if "REC" in headers and table.select_one("th.mod-record"):
            labels = tuple(headers[headers.index("REC") :])
            rows = []
            for tr in table.select("tbody tr"):
                team = tr.select_one(".event-group-team-name")
                if not team:
                    continue
                # The nested region label is not part of the team name.
                name = " ".join(team.find_all(string=True, recursive=False)).strip()
                values = tuple(c.get_text(strip=True) for c in tr.select("td.mod-stat"))
                if name and len(values) == len(labels):
                    rows.append((name, *values))
            if rows:
                title = _text(table, "th.mod-title") or f"Group {len(result) + 1}"
                result.append(GroupTable(title, ("Team", *labels), tuple(rows)))
            continue
        if not {"W", "L"}.issubset(headers):
            continue
        # Some group tables use a colspan for the seed and team. Numeric
        # columns from W onwards are aligned at the right edge of each row.
        labels = tuple(headers[headers.index("W") :])
        if "L" not in labels:
            continue
        rows: list[tuple[str, ...]] = []
        for tr in table.select("tr"):
            cells = tr.select("td")
            team = tr.select_one('a[href^="/team/"]')
            if not team or len(cells) <= len(labels):
                continue
            name = (
                (_text(team, ".text-of, .team-name") or team.get_text(" ", strip=True))
                .removesuffix("Spoiler hidden")
                .strip()
            )
            values = tuple(c.get_text(" ", strip=True) for c in cells[-len(labels) :])
            if name and values[0].isdigit() and values[labels.index("L")].isdigit():
                rows.append((name, *values))
        if rows:
            heading = table.find_previous(
                class_=re.compile(r"^(wf-label|event-group-name|group-name)$")
            )
            title = heading.get_text(" ", strip=True) if heading else ""
            result.append(
                GroupTable(
                    title or f"Group {len(result) + 1}", ("Team", *labels), tuple(rows)
                )
            )
    return result
