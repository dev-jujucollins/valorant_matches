"""SQLite snapshots of finished events and distant future schedules."""

import json
import logging
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from valorant_matches.config import BASE_URL, CACHE_DIR
from valorant_matches.scraping.matches import ListingRow

logger = logging.getLogger("valorant_matches")


def _key(url: str, future: bool) -> str:
    """Ignore older snapshots that could omit rows with truncated URLs."""
    return f"v2:{'future' if future else 'completed'}:{url}"


def _cacheable(rows: list[ListingRow], future: bool) -> bool:
    """Require complete results or an entire tournament still days away."""
    if not rows:
        return future
    for row in rows:
        if not (
            row.has_details
            and isinstance(row.url, str)
            and row.url.startswith(f"{BASE_URL}/")
            and isinstance(row.team1, str)
            and isinstance(row.team2, str)
            and isinstance(row.stage, str)
            and isinstance(row.schedule, str)
        ):
            return False
        if future:
            if not (
                row.status == "upcoming"
                and row.score is None
                and isinstance(row.countdown, str)
                and re.match(r"^[1-9]\d*d\b", row.countdown)
            ):
                return False
        elif (
            row.status != "completed" or not isinstance(row.score, str) or not row.score
        ):
            return False
    return True


class History:
    """Avoid re-downloading entire past events during schedule refreshes."""

    def __init__(self, directory: Path = CACHE_DIR) -> None:
        self.path = directory / "history.sqlite3"

    def read(self, url: str, *, future: bool = False) -> list[ListingRow] | None:
        """Reuse results for a day, empty listings for 15 minutes and distant ones for 5."""
        if not self.path.exists():
            return None
        try:
            with closing(sqlite3.connect(self.path)) as db:
                row = db.execute(
                    "SELECT updated, payload FROM listings WHERE url=?",
                    (_key(url, future),),
                ).fetchone()
            if row:
                updated, payload = row
                ttl = (900 if payload == "[]" else 300) if future else 86400
                if 0 <= time.time() - updated < ttl:
                    entries = [ListingRow(**data) for data in json.loads(payload)]
                    if _cacheable(entries, future):
                        return entries
        except (sqlite3.Error, TypeError, ValueError) as exc:
            logger.warning("Could not read history for %s: %s", url, exc)
        return None

    def save(self, url: str, rows: list[ListingRow], *, future: bool = False) -> None:
        """Replace or invalidate a previous snapshot after a successful fetch."""
        key = _key(url, future)
        try:
            if not _cacheable(rows, future):
                if self.path.exists():
                    with closing(sqlite3.connect(self.path)) as db, db:
                        db.execute("DELETE FROM listings WHERE url=?", (key,))
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS listings (url TEXT PRIMARY KEY, updated REAL, payload TEXT)"
                )
                db.execute(
                    "INSERT OR REPLACE INTO listings VALUES(?,?,?)",
                    (key, time.time(), json.dumps([asdict(item) for item in rows])),
                )
        except (OSError, sqlite3.Error) as exc:
            logger.warning("Could not cache history for %s: %s", url, exc)
