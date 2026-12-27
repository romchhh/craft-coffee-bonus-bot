"""Quest notifications with opt-out, daily cap, quiet hours, dedup (TZ block 11)."""
from __future__ import annotations

import logging
from datetime import datetime

from database_functions import quest_engine_db as qdb
from database_functions.client_db import get_user, is_mailing_opted_out
from utils.kyiv_time import KYIV_TZ, now_kyiv

log = logging.getLogger(__name__)

# In-memory outbox for tests / Mini App inbox
OUTBOX: list[dict] = []


def _window() -> tuple[str, str]:
    return qdb.get_setting("notify_window_start", "09:00"), qdb.get_setting("notify_window_end", "20:00")


def in_marketing_window(now: datetime | None = None) -> bool:
    now = now or now_kyiv()
    start, end = _window()
    hm = now.strftime("%H:%M")
    if start <= end:
        return start <= hm < end
    return hm >= start or hm < end


def queue_completion_notice(user_id: int, events: list[dict]) -> None:
    """Service notice: reward already on balance — may send immediately (11.8)."""
    if not events:
        return
    total = sum(float(e.get("reward_uah") or 0) for e in events)
    titles = ", ".join(str(e.get("title") or "Квест") for e in events)
    text = f"🎉 Виконано: {titles}. +{total:g} Крафтиків уже на балансі."
    key = f"reward:{user_id}:{','.join(str(e.get('completion_id')) for e in events)}"
    _emit(
        user_id,
        events[0].get("quest_id"),
        "reward",
        text,
        key,
        marketing=False,
    )


def maybe_marketing(
    user_id: int,
    quest_id: int,
    ntype: str,
    text: str,
    *,
    cfg: dict | None = None,
) -> bool:
    flags = (cfg or {}).get("notifications") or {}
    if flags and flags.get(ntype) is False:
        return False
    if is_mailing_opted_out(user_id):
        qdb.log_notify(
            dedup_key=f"skipopt:{ntype}:{quest_id}:{user_id}",
            quest_id=quest_id,
            user_id=user_id,
            ntype=ntype,
            channel="telegram",
            status="opt_out",
        )
        return False
    if not in_marketing_window():
        return False
    day = now_kyiv().strftime("%Y-%m-%d")
    limit = int(qdb.get_setting("notify_daily_limit", "2") or 2)
    if qdb.count_marketing_today(user_id, day) >= limit:
        return False
    key = f"{ntype}:{quest_id}:{user_id}:{day}"
    return _emit(user_id, quest_id, ntype, text, key, marketing=True)


def _emit(user_id: int, quest_id: int | None, ntype: str, text: str, key: str, *, marketing: bool) -> bool:
    if qdb.notify_seen(key):
        return False
    qdb.log_notify(
        dedup_key=key,
        quest_id=quest_id,
        user_id=user_id,
        ntype=ntype,
        channel="miniapp",
        status="sent",
    )
    OUTBOX.append(
        {
            "user_id": user_id,
            "quest_id": quest_id,
            "ntype": ntype,
            "text": text,
            "marketing": marketing,
            "key": key,
        }
    )
    return True


def inbox_for(user_id: int) -> list[dict]:
    return [x for x in OUTBOX if int(x["user_id"]) == int(user_id)]
