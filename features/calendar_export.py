"""Export upcoming matches as a standards-compatible iCalendar file."""

from __future__ import annotations

from datetime import UTC, timedelta

from core.pandascore import Match


def matches_to_ics(matches: list[Match]) -> bytes:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ArenaSchedule//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for match in matches:
        start = match.begin_at.astimezone(UTC)
        end = start + timedelta(hours=max(match.best_of or 1, 1))
        lines.extend(
            (
                "BEGIN:VEVENT",
                f"UID:match-{_escape(match.id)}@arenaschedule",
                f"DTSTART:{start:%Y%m%dT%H%M%SZ}",
                f"DTEND:{end:%Y%m%dT%H%M%SZ}",
                f"SUMMARY:{_escape(match.opponents)}",
                f"DESCRIPTION:{_escape(match.game + ' · ' + match.league)}",
                "BEGIN:VALARM",
                "TRIGGER:-PT15M",
                "ACTION:DISPLAY",
                "DESCRIPTION:比赛将在 15 分钟后开始",
                "END:VALARM",
                "END:VEVENT",
            )
        )
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
