"""Quest schedule windows in Europe/Kyiv (TZ block 05)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from utils.kyiv_time import KYIV_TZ, parse_dt


def as_kyiv(dt: datetime | str | None) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        parsed = parse_dt(dt)
        if not parsed:
            return None
        dt = parsed
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KYIV_TZ)
    return dt.astimezone(KYIV_TZ)


def _hm(raw: str | None) -> tuple[int, int] | None:
    if not raw:
        return None
    s = str(raw).strip()
    try:
        hh, mm = s.split(":")[:2]
        return int(hh), int(mm)
    except Exception:
        return None


def _minutes(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


def weekday_mon0(dt: datetime) -> int:
    return dt.weekday()  # Monday = 0


def in_time_windows(dt: datetime, windows: list[dict] | None, *, all_day: bool) -> bool:
    """Start inclusive, end exclusive. Overnight windows supported."""
    if all_day or not windows:
        return True
    mins = _minutes(dt)
    for w in windows:
        start = _hm(w.get("start") or w.get("from"))
        end = _hm(w.get("end") or w.get("to"))
        if not start or not end:
            continue
        a = start[0] * 60 + start[1]
        b = end[0] * 60 + end[1]
        if a == b:
            return True
        if a < b:
            if a <= mins < b:
                return True
        else:
            # overnight, e.g. 22:00–02:00
            if mins >= a or mins < b:
                return True
    return False


def windows_for_day(schedule: dict, dt: datetime) -> tuple[bool, list[dict]]:
    day_hours = schedule.get("day_hours") or {}
    key = str(weekday_mon0(dt))
    if key in day_hours:
        spec = day_hours[key] or {}
        if isinstance(spec, list):
            return False, spec
        all_day = bool(spec.get("all_day"))
        return all_day, list(spec.get("windows") or [])
    all_day = bool(schedule.get("all_day", True))
    return all_day, list(schedule.get("windows") or [])


def weekday_allowed(schedule: dict, dt: datetime) -> bool:
    days = schedule.get("weekdays")
    if days is None:
        preset = str(schedule.get("days_preset") or "all")
        if preset == "weekdays":
            days = [0, 1, 2, 3, 4]
        elif preset == "weekend":
            days = [5, 6]
        else:
            return True
    try:
        allowed = {int(x) for x in days}
    except Exception:
        return True
    return weekday_mon0(dt) in allowed


def receipt_in_schedule(schedule: dict, closed_at: datetime) -> bool:
    dt = as_kyiv(closed_at)
    if not dt:
        return False
    if not weekday_allowed(schedule, dt):
        return False
    all_day, windows = windows_for_day(schedule, dt)
    return in_time_windows(dt, windows, all_day=all_day)


def period_key(repeat_mode: str, dt: datetime) -> str:
    d = as_kyiv(dt) or dt
    mode = str(repeat_mode or "once")
    if mode == "daily":
        return d.strftime("%Y-%m-%d")
    if mode == "weekly":
        monday = d.date() - timedelta(days=d.weekday())
        return f"W{monday.isoformat()}"
    if mode == "monthly":
        return d.strftime("%Y-%m")
    return "all"


def next_activation(schedule: dict, now: datetime) -> datetime | None:
    """Next moment the quest becomes active by hours/days (for countdown)."""
    dt = as_kyiv(now) or now
    for i in range(0, 8 * 24 * 4):
        cand = dt + timedelta(minutes=15 * i)
        if weekday_allowed(schedule, cand):
            all_day, windows = windows_for_day(schedule, cand)
            if in_time_windows(cand, windows, all_day=all_day):
                return cand.replace(second=0, microsecond=0)
    return None


def parse_bound(raw: Any) -> datetime | None:
    if not raw:
        return None
    return as_kyiv(raw if isinstance(raw, datetime) else str(raw))
