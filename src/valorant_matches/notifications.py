"""Opt-in reminders shared by foreground and menu bar refreshes."""

import logging
import math
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from valorant_matches.config import APP_DIR
from valorant_matches.scraping.client import TeamFilter
from valorant_matches.scraping.matches import Match

logger = logging.getLogger("valorant_matches")


def _send(message: str) -> bool:
    """Pass untrusted team names as data, never as executable source."""
    env = dict(os.environ, VCT_ALERT=message)
    if sys.platform == "darwin":
        command = [
            "osascript",
            "-e",
            'display notification (system attribute "VCT_ALERT") with title "VCT · Starting soon"',
        ]
    elif sys.platform == "win32":
        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            """
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon = New-Object System.Windows.Forms.NotifyIcon
$icon.Icon = [System.Drawing.SystemIcons]::Information
$icon.Visible = $true
$icon.ShowBalloonTip(5000, 'VCT', $env:VCT_ALERT, [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 5
$icon.Dispose()
""",
        ]
    else:
        command = ["notify-send", "--", "VCT · Starting soon", message]
    try:
        subprocess.run(command, check=True, env=env, timeout=10, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Desktop notification failed: %s", exc)
        return False
    return True


def remind(
    matches: list[Match],
    favorites: list[str],
    *,
    now: datetime | None = None,
    directory: Path = APP_DIR,
) -> int:
    """Send once per favorite match/start time across concurrent processes."""
    if not favorites:
        return 0
    instant = now or datetime.now(UTC)
    selected = TeamFilter(favorites=tuple(favorites))
    sent = 0
    for match in matches:
        if (
            match.status != "upcoming"
            or not match.starts_at
            or not selected.accepts(match)
        ):
            continue
        seconds = (
            match.starts_at.astimezone(UTC) - instant.astimezone(UTC)
        ).total_seconds()
        if not 0 < seconds <= 900:
            continue
        key = f"{match.url.split('/')[3]}:{match.starts_at.timestamp()}"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(directory / "alerts.sqlite3")) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, start REAL)"
                )
                db.execute(
                    "DELETE FROM sent WHERE start < ?", (instant.timestamp() - 86400,)
                )
                if db.execute(
                    "INSERT OR IGNORE INTO sent VALUES(?,?)",
                    (key, match.starts_at.timestamp()),
                ).rowcount:
                    if _send(
                        f"{match.team1} vs {match.team2} · in {math.ceil(seconds / 60)} min"
                    ):
                        sent += 1
                    else:
                        db.rollback()
        except (OSError, sqlite3.Error) as exc:
            logger.warning("Could not record reminder for %s: %s", match.url, exc)
    return sent
