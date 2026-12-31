"""Admin statistics period: all time, presets, one day, custom range."""
from __future__ import annotations

from calendar import Calendar
from datetime import date, timedelta

from utils.kyiv_time import now_kyiv

MONTHS_UK = (
    "",
    "Січень",
    "Лютий",
    "Березень",
    "Квітень",
    "Травень",
    "Червень",
    "Липень",
    "Серпень",
    "Вересень",
    "Жовтень",
    "Листопад",
    "Грудень",
)
WEEKDAYS_UK = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд")


def today_kyiv() -> date:
    return now_kyiv().date()


def parse_ymd(raw: str | None) -> date | None:
    s = str(raw or "").strip().replace("-", "")
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def ymd(d: date) -> str:
    return d.strftime("%Y%m%d")


def month_key(d: date) -> str:
    return d.strftime("%Y%m")


def parse_month(raw: str | None) -> date:
    s = str(raw or "").strip()
    if len(s) == 6 and s.isdigit():
        try:
            return date(int(s[:4]), int(s[4:6]), 1)
        except ValueError:
            pass
    t = today_kyiv()
    return date(t.year, t.month, 1)


def shift_month(d: date, delta: int) -> date:
    month = d.month - 1 + int(delta)
    year = d.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def period_from_token(token: str | None) -> dict:
    """Return {kind, start, end, label, token}. Dates are inclusive Kyiv days."""
    raw = str(token or "all").strip() or "all"
    today = today_kyiv()
    if raw in {"all", "today", "yest", "d7", "d30"}:
        if raw == "all":
            return {"kind": "all", "start": None, "end": None, "label": "весь час", "token": "all"}
        if raw == "today":
            return {"kind": "today", "start": today, "end": today, "label": f"сьогодні, {today.strftime('%d.%m.%Y')}", "token": "today"}
        if raw == "yest":
            day = today - timedelta(days=1)
            return {"kind": "yesterday", "start": day, "end": day, "label": f"вчора, {day.strftime('%d.%m.%Y')}", "token": "yest"}
        if raw == "d7":
            start = today - timedelta(days=6)
            return {"kind": "d7", "start": start, "end": today, "label": "останні 7 днів", "token": "d7"}
        start = today - timedelta(days=29)
        return {"kind": "d30", "start": start, "end": today, "label": "останні 30 днів", "token": "d30"}
    if raw.startswith("day:"):
        day = parse_ymd(raw.split(":", 1)[-1])
        if day:
            return {
                "kind": "day",
                "start": day,
                "end": day,
                "label": day.strftime("%d.%m.%Y"),
                "token": f"day:{ymd(day)}",
            }
    if raw.startswith("rng:"):
        parts = raw.split(":")
        if len(parts) == 3:
            a = parse_ymd(parts[1])
            b = parse_ymd(parts[2])
            if a and b:
                start, end = (a, b) if a <= b else (b, a)
                label = start.strftime("%d.%m.%Y") if start == end else f"{start.strftime('%d.%m.%Y')} — {end.strftime('%d.%m.%Y')}"
                return {"kind": "range", "start": start, "end": end, "label": label, "token": f"rng:{ymd(start)}:{ymd(end)}"}
    return period_from_token("all")


def bounds(period: dict) -> tuple[str | None, str | None]:
    """Inclusive start / exclusive end as Kyiv wall-time strings."""
    start = period.get("start")
    end = period.get("end")
    if not start or not end:
        return None, None
    start_s = f"{start.isoformat()} 00:00:00"
    end_s = f"{(end + timedelta(days=1)).isoformat()} 00:00:00"
    return start_s, end_s


def month_days(year: int, month: int) -> list[list[int]]:
    return Calendar(firstweekday=0).monthdayscalendar(year, month)
