"""Mini App payloads for constructor quests."""
from __future__ import annotations

from database_functions import quest_engine_db as qdb
from database_functions.client_db import get_user
from services.quest_admin import merge_config
from services.quest_conditions import assign_leaf_ids, evaluate_tree, walk_leaves
from services.quest_catalog import leaf_names, load_maps, targets_for_config
from services.quest_engine import _user_allowed
from services.quest_schedule import next_activation, parse_bound, receipt_in_schedule
from utils.kyiv_time import now_kyiv


def _visible_status(status: str) -> bool:
    return status in {
        qdb.STATUS_ACTIVE,
        qdb.STATUS_SCHEDULED,
        qdb.STATUS_PAUSED,
        qdb.STATUS_LIMIT,
        qdb.STATUS_ENDED,
        qdb.STATUS_TESTING,
        qdb.STATUS_ARCHIVED,
    }


def client_quest_card(quest: dict, user: dict, *, detail: bool = False) -> dict | None:
    cfg = merge_config(quest.get("config") or {}, {})
    uid = int(user["user_id"])
    part = qdb.get_participant(int(quest["id"]), uid)
    now = now_kyiv()
    status = quest["status"]
    sched = cfg.get("schedule") or {}
    starts = parse_bound(sched.get("starts_at"))
    if status == qdb.STATUS_SCHEDULED and not sched.get("show_before_start", True):
        return None
    if status == qdb.STATUS_TESTING and not int(user.get("is_test_account") or 0):
        return None
    if not _user_allowed(quest, cfg, user, part, now) and not part:
        return None
    conditions = assign_leaf_ids(cfg.get("conditions") or {})
    leaves_prog = ((part or {}).get("progress") or {}).get("leaves") or {}
    _done, ui = evaluate_tree(conditions, leaves_prog, None, cfg)
    hours_ok = receipt_in_schedule(sched, now) if status == qdb.STATUS_ACTIVE else False
    next_at = None if hours_ok else next_activation(sched, now)
    ends = parse_bound(sched.get("ends_at"))
    personal = (part or {}).get("personal_ends_at")
    reward = cfg.get("reward") or {}
    reward_label = (
        f"{reward.get('percent')}% Крафтиків"
        if reward.get("type") == "percent"
        else f"+{reward.get('amount')} Крафтиків"
    )
    unseen = True
    views_row = None
    from database_functions.db import get_connection

    views_row = get_connection().execute(
        "SELECT 1 FROM quest_views WHERE quest_id = ? AND user_id = ?",
        (int(quest["id"]), uid),
    ).fetchone()
    unseen = views_row is None
    try:
        _products, _categories, spots = load_maps()
        targets = targets_for_config(cfg)
    except Exception:
        spots = {}
        targets = []
    for row in ui:
        leaf = next((lf for lf in walk_leaves(conditions) if str(lf.get("id")) == str(row.get("id"))), None)
        if not leaf:
            continue
        try:
            names = leaf_names(leaf)
        except Exception:
            names = []
        if names:
            row["label"] = f"{row.get('label')}: {', '.join(names[:4])}"
            row["products"] = names
    contribs = []
    if detail:
        for c in qdb.list_contributions(int(quest["id"]), uid)[-20:]:
            rec = qdb.get_receipt(c["transaction_id"]) or {}
            spot = spots.get(str(rec.get("spot_id") or "")) or {}
            contribs.append(
                {
                    "transaction_id": c["transaction_id"],
                    "closed_at": rec.get("closed_at"),
                    "spot_id": rec.get("spot_id"),
                    "spot_name": spot.get("spot_name") or "",
                    "payed_sum_uah": rec.get("payed_sum_uah"),
                    "products": [str(p.get("name") or p.get("product_id") or "") for p in (rec.get("products") or [])][:8],
                }
            )
    cover = cfg.get("image_path") or ""
    if not cover:
        cover = next((t.get("photo_url") or "" for t in targets if t.get("photo_url")), "")
    return {
        "id": quest["id"],
        "public_id": quest.get("public_id"),
        "category": cfg.get("category") or quest.get("category"),
        "title": cfg.get("title") or quest.get("title"),
        "emoji": cfg.get("emoji") or "☕",
        "image_path": cover,
        "targets": targets,
        "short_description": cfg.get("short_description") or "",
        "rules_text": cfg.get("rules_text") or "",
        "reward_label": reward_label,
        "reward": reward,
        "status": status,
        "participation_mode": cfg.get("participation_mode") or "auto",
        "activated": bool((part or {}).get("activated_at")),
        "needs_activation": (cfg.get("participation_mode") == "manual") and not (part or {}).get("activated_at"),
        "progress": ui,
        "completions": int((part or {}).get("completions") or 0),
        "reward_sum": float((part or {}).get("reward_sum") or 0),
        "hours_active": hours_ok,
        "next_activation": next_at.strftime("%Y-%m-%d %H:%M:%S") if next_at else None,
        "ends_at": ends.strftime("%Y-%m-%d %H:%M:%S") if ends else None,
        "personal_ends_at": personal,
        "starts_at": starts.strftime("%Y-%m-%d %H:%M:%S") if starts else None,
        "sort_priority": int(cfg.get("sort_priority") or quest.get("sort_priority") or 100),
        "limit_exhausted": status == qdb.STATUS_LIMIT,
        "unseen": unseen,
        "history": contribs,
        "sync_note": "Чек із Poster може зʼявитися з невеликою затримкою.",
        "repeat_mode": cfg.get("repeat_mode"),
    }


def _sort_cards(cards: list[dict]) -> list[dict]:
    def key(c):
        prog = 0.0
        tgt = 0.0
        for p in c.get("progress") or []:
            prog += float(p.get("progress") or 0)
            tgt += float(p.get("target") or 0)
        ratio = (prog / tgt) if tgt else 0
        ends = c.get("ends_at") or "9999"
        return (int(c.get("sort_priority") or 100), -ratio, ends)

    return sorted(cards, key=key)


def client_payload(user_id: int) -> dict:
    user = get_user(int(user_id)) or {"user_id": int(user_id), "registered": 1}
    cards = []
    history = []
    unseen = 0
    done_n = 0
    earned = 0.0
    for q in qdb.list_quests():
        if not _visible_status(q["status"]):
            continue
        card = client_quest_card(q, user)
        if not card:
            continue
        if card.get("unseen") and q["status"] in {qdb.STATUS_ACTIVE, qdb.STATUS_SCHEDULED}:
            unseen += 1
        ended = q["status"] in {qdb.STATUS_ENDED, qdb.STATUS_ARCHIVED}
        completed = int(card.get("completions") or 0) > 0
        if completed or ended:
            history.append(card)
            if completed:
                done_n += int(card.get("completions") or 0)
                earned += float(card.get("reward_sum") or 0)
        if q["status"] in {qdb.STATUS_ACTIVE, qdb.STATUS_SCHEDULED, qdb.STATUS_PAUSED, qdb.STATUS_TESTING, qdb.STATUS_LIMIT}:
            repeat = str((card.get("repeat_mode") or "once"))
            if int(card.get("completions") or 0) > 0 and repeat == "once":
                continue
            cards.append(card)
    cards = _sort_cards(cards)
    by_cat = {"quest": [], "promo": [], "personal": []}
    for c in cards:
        by_cat.setdefault(c.get("category") or "quest", []).append(c)
    featured = cards[:3]
    return {
        "constructor": cards,
        "by_category": by_cat,
        "featured": featured,
        "history": history,
        "unseen": unseen,
        "stats": {"completions": done_n, "kraftyky": round(earned, 2)},
        "sync_note": "Чек із Poster може зʼявитися з невеликою затримкою.",
    }


def mark_seen(user_id: int, quest_id: int) -> None:
    qdb.log_view(int(quest_id), int(user_id))
