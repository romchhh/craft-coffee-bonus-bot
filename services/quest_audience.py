"""Audience filters for quests (TZ block 06). Unknown demographics are never guessed."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from database_functions.db import get_connection
from utils.kyiv_time import now_kyiv, parse_dt

FILTER_TYPES = (
    "all",
    "registered_from",
    "registered_to",
    "age_min",
    "age_max",
    "gender",
    "birthday_month",
    "cashback_tier",
    "charges_min",
    "charges_max",
    "bonus_min",
    "bonus_max",
    "purchases_min",
    "purchases_max",
    "no_purchases",
    "last_purchase_before_days",
    "last_purchase_after_days",
    "spent_min",
    "spent_max",
    "avg_check_min",
    "avg_check_max",
    "visited_spot",
    "not_visited_spot",
    "bought_product",
    "invited_min",
    "quest_completed",
    "manual_ids",
)


def _age(birthday: str | None, today: date) -> int | None:
    if not birthday or birthday in {"", "0000-00-00"} or len(str(birthday)) < 10:
        return None
    try:
        b = datetime.strptime(str(birthday)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    years = today.year - b.year
    if (today.month, today.day) < (b.month, b.day):
        years -= 1
    return years


def _empty_stats() -> dict[str, Any]:
    return {
        "purchases": 0,
        "spent": 0.0,
        "avg": 0.0,
        "last_at": None,
        "spots": set(),
        "products": set(),
        "invited": 0,
    }


def _user_stats(user_id: int) -> dict[str, Any]:
    conn = get_connection()
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS n,
            COALESCE(SUM(payed_sum_uah), 0) AS spent,
            MAX(COALESCE(NULLIF(date_close, ''), processed_at)) AS last_at
        FROM processed_transactions
        WHERE telegram_user_id = ?
        """,
        (int(user_id),),
    ).fetchone()
    n = int(row["n"] or 0) if row else 0
    spent = float(row["spent"] or 0) if row else 0.0
    spots = {
        str(r["spot_id"])
        for r in conn.execute(
            "SELECT DISTINCT spot_id FROM processed_transactions WHERE telegram_user_id = ? AND spot_id IS NOT NULL",
            (int(user_id),),
        ).fetchall()
        if r["spot_id"] is not None
    }
    products: set[str] = set()
    for r in conn.execute(
        "SELECT products_json FROM processed_transactions WHERE telegram_user_id = ?",
        (int(user_id),),
    ).fetchall():
        raw = r["products_json"]
        if not raw:
            continue
        try:
            import json

            for line in json.loads(raw) or []:
                pid = str((line or {}).get("product_id") or "")
                if pid:
                    products.add(pid)
        except Exception:
            continue
    invited = int(
        conn.execute(
            "SELECT COUNT(*) FROM referrals WHERE referrer_user_id = ? AND status = 'paid'",
            (int(user_id),),
        ).fetchone()[0]
        or 0
    )
    return {
        "purchases": n,
        "spent": spent,
        "avg": (spent / n) if n else 0.0,
        "last_at": row["last_at"] if row else None,
        "spots": spots,
        "products": products,
        "invited": invited,
    }


def load_all_stats() -> dict[int, dict[str, Any]]:
    """One pass over receipts/referrals instead of per-user queries."""
    import json

    conn = get_connection()
    stats: dict[int, dict[str, Any]] = {}

    def bucket(uid: int) -> dict[str, Any]:
        if uid not in stats:
            stats[uid] = _empty_stats()
        return stats[uid]

    for r in conn.execute(
        """
        SELECT telegram_user_id,
               COUNT(*) AS n,
               COALESCE(SUM(payed_sum_uah), 0) AS spent,
               MAX(COALESCE(NULLIF(date_close, ''), processed_at)) AS last_at
        FROM processed_transactions
        WHERE telegram_user_id IS NOT NULL
        GROUP BY telegram_user_id
        """
    ).fetchall():
        uid = int(r["telegram_user_id"])
        n = int(r["n"] or 0)
        spent = float(r["spent"] or 0)
        item = bucket(uid)
        item["purchases"] = n
        item["spent"] = spent
        item["avg"] = (spent / n) if n else 0.0
        item["last_at"] = r["last_at"]
    for r in conn.execute(
        """
        SELECT DISTINCT telegram_user_id, spot_id
        FROM processed_transactions
        WHERE telegram_user_id IS NOT NULL AND spot_id IS NOT NULL
        """
    ).fetchall():
        bucket(int(r["telegram_user_id"]))["spots"].add(str(r["spot_id"]))
    for r in conn.execute(
        """
        SELECT telegram_user_id, products_json
        FROM processed_transactions
        WHERE telegram_user_id IS NOT NULL AND products_json IS NOT NULL AND products_json != ''
        """
    ).fetchall():
        products = bucket(int(r["telegram_user_id"]))["products"]
        try:
            for line in json.loads(r["products_json"]) or []:
                pid = str((line or {}).get("product_id") or "")
                if pid:
                    products.add(pid)
        except Exception:
            continue
    try:
        for r in conn.execute(
            """
            SELECT referrer_user_id, COUNT(*) AS n
            FROM referrals
            WHERE status = 'paid'
            GROUP BY referrer_user_id
            """
        ).fetchall():
            bucket(int(r["referrer_user_id"]))["invited"] = int(r["n"] or 0)
    except Exception:
        pass
    return stats


def _match_leaf(user: dict, stats: dict, cond: dict, *, at: datetime | None = None) -> bool | None:
    """True/False, or None if required demographic is unknown (do not assume)."""
    typ = str(cond.get("type") or "")
    today = (at or now_kyiv()).date()
    if typ in {"", "all"}:
        return True
    if typ == "registered_from":
        raw = user.get("registered_at") or user.get("join_date")
        dt = parse_dt(raw)
        bound = parse_dt(cond.get("value") or cond.get("date"))
        if not dt or not bound:
            return False
        return dt >= bound
    if typ == "registered_to":
        raw = user.get("registered_at") or user.get("join_date")
        dt = parse_dt(raw)
        bound = parse_dt(cond.get("value") or cond.get("date"))
        if not dt or not bound:
            return False
        return dt <= bound
    if typ == "age_min":
        age = _age(user.get("birthday"), today)
        if age is None:
            return None
        return age >= int(cond.get("value") or 0)
    if typ == "age_max":
        age = _age(user.get("birthday"), today)
        if age is None:
            return None
        return age <= int(cond.get("value") or 0)
    if typ == "gender":
        g = (user.get("gender") or "").strip().lower()
        if not g:
            return None
        want = str(cond.get("value") or "").strip().lower()
        return g == want
    if typ == "birthday_month":
        b = user.get("birthday") or ""
        if not b or b in {"0000-00-00"} or len(str(b)) < 7:
            return None
        try:
            month = int(str(b)[5:7])
        except ValueError:
            return None
        return month == int(cond.get("value") or 0)
    if typ == "cashback_tier":
        return int(user.get("loyalty_tier") or 1) == int(cond.get("value") or 1)
    if typ == "charges_min":
        return float(user.get("charge_points") or 0) + 1e-9 >= float(cond.get("value") or 0)
    if typ == "charges_max":
        return float(user.get("charge_points") or 0) <= float(cond.get("value") or 0) + 1e-9
    if typ == "bonus_min":
        bal = user.get("last_known_bonus")
        if bal is None:
            return None
        return float(bal) + 1e-9 >= float(cond.get("value") or 0)
    if typ == "bonus_max":
        bal = user.get("last_known_bonus")
        if bal is None:
            return None
        return float(bal) <= float(cond.get("value") or 0) + 1e-9
    if typ == "purchases_min":
        return stats["purchases"] >= int(cond.get("value") or 0)
    if typ == "purchases_max":
        return stats["purchases"] <= int(cond.get("value") or 0)
    if typ == "no_purchases":
        return stats["purchases"] == 0
    if typ == "last_purchase_before_days":
        last = parse_dt(stats.get("last_at"))
        if not last:
            return True
        days = int(cond.get("days") or cond.get("value") or 0)
        return (today - last.date()).days >= days
    if typ == "last_purchase_after_days":
        last = parse_dt(stats.get("last_at"))
        if not last:
            return False
        days = int(cond.get("days") or cond.get("value") or 0)
        return (today - last.date()).days <= days
    if typ == "spent_min":
        return stats["spent"] + 1e-9 >= float(cond.get("value") or 0)
    if typ == "spent_max":
        return stats["spent"] <= float(cond.get("value") or 0) + 1e-9
    if typ == "avg_check_min":
        return stats["avg"] + 1e-9 >= float(cond.get("value") or 0)
    if typ == "avg_check_max":
        return stats["avg"] <= float(cond.get("value") or 0) + 1e-9
    if typ == "visited_spot":
        want = {str(x) for x in (cond.get("spot_ids") or [cond.get("value")]) if x is not None}
        return bool(want & stats["spots"])
    if typ == "not_visited_spot":
        want = {str(x) for x in (cond.get("spot_ids") or [cond.get("value")]) if x is not None}
        return not bool(want & stats["spots"])
    if typ == "bought_product":
        want = {str(x) for x in (cond.get("product_ids") or [cond.get("value")]) if x is not None}
        return bool(want & stats["products"])
    if typ == "invited_min":
        return stats["invited"] >= int(cond.get("value") or 0)
    if typ == "quest_completed":
        qid = int(cond.get("quest_id") or cond.get("value") or 0)
        row = get_connection().execute(
            "SELECT completions FROM quest_participants WHERE quest_id = ? AND user_id = ?",
            (qid, int(user["user_id"])),
        ).fetchone()
        return bool(row and int(row["completions"] or 0) > 0)
    if typ == "manual_ids":
        ids = {int(x) for x in (cond.get("user_ids") or [])}
        return int(user["user_id"]) in ids
    return True


def eval_filters(user: dict, node: dict | None, *, at: datetime | None = None, stats: dict | None = None) -> bool:
    if not node:
        return True
    stats = stats or _user_stats(int(user["user_id"]))
    op = str(node.get("op") or "").lower()
    items = node.get("items")
    exclude = bool(node.get("exclude"))
    if op in {"and", "or"} or items:
        flags = []
        unknown = False
        for it in items or []:
            r = eval_filters(user, it, at=at, stats=stats)
            flags.append(r)
        if (op or "and") == "or":
            ok = any(flags)
        else:
            ok = all(flags) if flags else True
        return (not ok) if exclude else ok
    leaf = _match_leaf(user, stats, node, at=at)
    if leaf is None:
        # Unknown age/gender/birthday — exclude rather than guess
        ok = False
    else:
        ok = bool(leaf)
    return (not ok) if exclude else ok


def list_registered_users() -> list[dict]:
    rows = get_connection().execute(
        "SELECT * FROM users WHERE registered = 1 AND IFNULL(card_deleted_at, '') = ''"
    ).fetchall()
    return [dict(r) for r in rows]


def user_matches_audience(user: dict, audience: dict, *, at: datetime | None = None, stats: dict | None = None) -> bool:
    aud = audience or {}
    uid = int(user["user_id"])
    exclude_ids = {int(x) for x in (aud.get("exclude_user_ids") or [])}
    if uid in exclude_ids:
        return False
    if aud.get("exclude_staff", True) and int(user.get("is_staff") or 0) and not aud.get("allow_staff"):
        return False
    if int(user.get("is_test_account") or 0) and not aud.get("include_test"):
        # Test accounts only see testing quests unless explicitly included
        if not aud.get("testing"):
            return False
    filters = aud.get("filters")
    if not filters:
        return True
    return eval_filters(user, filters, at=at, stats=stats)


def preview_audience(audience: dict, *, at: datetime | None = None) -> list[dict]:
    out = []
    stats_map = load_all_stats()
    for u in list_registered_users():
        uid = int(u["user_id"])
        if user_matches_audience(u, audience, at=at, stats=stats_map.get(uid) or _empty_stats()):
            out.append(
                {
                    "user_id": u["user_id"],
                    "name": u.get("display_name") or u.get("user_first_name") or "",
                    "phone": u.get("user_phone") or "",
                }
            )
    return out
