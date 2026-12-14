"""Portable iCalendar exports for known match starts."""

from datetime import UTC, datetime

from valorant_matches.schedule import Fixture


def _escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\r", "")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _fold(line: str) -> str:
    """Wrap long UTF-8 lines at the iCalendar 75-octet boundary."""
    parts = [""]
    for char in line:
        if len((parts[-1] + char).encode()) > 75:
            parts.append(" ")
        parts[-1] += char
    return "\r\n".join(parts)


def calendar_text(fixtures: list[Fixture]) -> str:
    """Write UTC times with stable match UIDs and an estimated duration."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Valorant Matches//VCT//EN",
        "CALSCALE:GREGORIAN",
    ]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    for item in fixtures:
        m = item.match
        if m.status != "upcoming" or not m.starts_at:
            continue
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:vlr-{item.identifier}@valorant-matches",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{m.starts_at.astimezone(UTC):%Y%m%dT%H%M%SZ}",
                "DURATION:PT2H",
                f"SUMMARY:{_escape(m.team1)} vs {_escape(m.team2)}",
                f"DESCRIPTION:{_escape(item.event.name)} · {_escape(item.stage)}",
                f"URL:{_escape(m.url)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(map(_fold, lines)) + "\r\n"
