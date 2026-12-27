"""Quest analytics: 21 metrics, no double turnover (TZ block 13)."""
from __future__ import annotations

import csv
import io
from typing import Any

from database_functions import quest_engine_db as qdb
from database_functions.db import get_connection
from services.quest_audience import preview_audience


def _na(value):
    return "недоступно" if value is None else value


def quest_metrics(quest_id: int) -> dict[str, Any]:
    q = qdb.get_quest(quest_id)
    if not q:
        return {}
    cfg = q.get("config") or {}
    audience = preview_audience(cfg.get("audience") or {})
    parts = qdb.list_participants(quest_id)
    completions = qdb.list_completions(quest_id)
    views = qdb.count_views(quest_id)
    unique_finishers = {int(c["user_id"]) for c in completions}
    issued = sum(float(c["reward_uah"] or 0) for c in completions)

    # Purchases attributed: unique receipts that contributed
    conn = get_connection()
    rec_rows = conn.execute(
        """
        SELECT DISTINCT r.transaction_id, r.payed_sum_uah, r.payed_bonus_uah, r.full_sum_uah,
               r.spot_id, r.user_id, r.closed_at, r.products_json
        FROM quest_contributions c
        JOIN quest_receipts r ON r.transaction_id = c.transaction_id
        WHERE c.quest_id = ?
          AND r.transaction_id NOT LIKE 'ref%'
        """,
        (int(quest_id),),
    ).fetchall()
    tx_ids = [r["transaction_id"] for r in rec_rows]
    purchase_count = len(tx_ids)
    cash_sum = sum(float(r["payed_sum_uah"] or 0) for r in rec_rows)
    full_sum = sum(float(r["full_sum_uah"] or 0) for r in rec_rows)
    avg = (cash_sum / purchase_count) if purchase_count else 0.0

    spent_bonus = None
    burned = None
    leftover = None
    try:
        from database_functions.bonus_ledger_db import STATUS_POSTED

        ids = [str(c["id"]) for c in completions]
        if ids:
            # Spend/burn after quest credit cannot be perfectly attributed without lot tracing.
            spent_bonus = None
            burned = None
            leftover = None
    except Exception:
        pass

    by_spot: dict[str, int] = {}
    for r in rec_rows:
        sid = str(r["spot_id"] or "—")
        by_spot[sid] = by_spot.get(sid, 0) + 1

    conv = (len(unique_finishers) / len(audience)) if audience else 0.0
    participants_n = len([p for p in parts if p.get("activated_at") or (p.get("progress") or {})])

    return {
        "audience_size": len(audience),
        "unique_views": views,
        "participants": participants_n,
        "unique_finishers": len(unique_finishers),
        "completions": len(completions),
        "conversion": round(conv, 4),
        "kraftyky_issued": round(issued, 2),
        "kraftyky_spent": _na(spent_bonus),
        "kraftyky_burned": _na(burned),
        "kraftyky_left": _na(leftover),
        "purchases": purchase_count,
        "purchase_sum": round(full_sum, 2),
        "cash_sum": round(cash_sum, 2),
        "avg_check": round(avg, 2),
        "visit_frequency": round(purchase_count / participants_n, 2) if participants_n else 0,
        "target_products": _target_products(cfg, rec_rows),
        "by_spot": by_spot,
        "new_clients": _new_clients(rec_rows),
        "returned_clients": _returned_clients(rec_rows),
        "cogs": "недоступно",
        "gross_profit": "недоступно",
        "budget_spent": float(q.get("budget_spent") or 0),
        "budget_uah": cfg.get("budget_uah"),
        "receipt_ids": tx_ids,
    }


def _target_products(cfg: dict, rec_rows) -> dict:
    import json

    from services.quest_conditions import walk_leaves

    pids = set()
    for lf in walk_leaves(cfg.get("conditions") or {}):
        pids |= {str(x) for x in (lf.get("product_ids") or [])}
    qty = 0.0
    suma = 0.0
    if not pids:
        return {"qty": "недоступно", "sum": "недоступно"}
    for r in rec_rows:
        try:
            lines = json.loads(r["products_json"] or "[]")
        except Exception:
            lines = []
        for ln in lines:
            if str(ln.get("product_id") or "") in pids:
                qty += float(ln.get("count") or 0)
                suma += float(ln.get("sum_uah") or 0)
    return {"qty": qty, "sum": round(suma, 2)}


def _new_clients(rec_rows) -> int:
    conn = get_connection()
    n = 0
    seen = set()
    for r in rec_rows:
        uid = r["user_id"]
        if not uid or uid in seen:
            continue
        seen.add(uid)
        first = conn.execute(
            """
            SELECT MIN(COALESCE(NULLIF(date_close,''), processed_at)) AS first_at
            FROM processed_transactions WHERE telegram_user_id = ?
            """,
            (int(uid),),
        ).fetchone()
        if first and first["first_at"] and str(first["first_at"])[:19] == str(r["closed_at"] or "")[:19]:
            n += 1
    return n


def _returned_clients(rec_rows) -> int:
    conn = get_connection()
    n = 0
    seen = set()
    for r in rec_rows:
        uid = r["user_id"]
        if not uid or uid in seen:
            continue
        seen.add(uid)
        prev = conn.execute(
            """
            SELECT MAX(COALESCE(NULLIF(date_close,''), processed_at)) AS prev_at
            FROM processed_transactions
            WHERE telegram_user_id = ? AND COALESCE(NULLIF(date_close,''), processed_at) < ?
            """,
            (int(uid), r["closed_at"] or ""),
        ).fetchone()
        if prev and prev["prev_at"]:
            n += 1
    return n


def dashboard() -> dict:
    items = []
    total_issued = 0.0
    conn = get_connection()
    turnover = conn.execute(
        """
        SELECT COUNT(DISTINCT transaction_id) FROM quest_contributions
        WHERE transaction_id NOT LIKE 'ref%'
        """
    ).fetchone()[0]
    for q in qdb.list_quests():
        issued = float(q.get("budget_spent") or 0)
        completions = int(q.get("completions_total") or 0)
        total_issued += issued
        items.append(
            {
                "id": q["id"],
                "title": q.get("title"),
                "status": q.get("status"),
                "completions": completions,
                "conversion": completions,
                "kraftyky_issued": round(issued, 2),
            }
        )
    items.sort(key=lambda x: (-int(x.get("completions") or 0), -float(x.get("kraftyky_issued") or 0)))
    return {
        "quests": items,
        "unique_receipts_turnover_count": int(turnover or 0),
        "kraftyky_issued_total": round(total_issued, 2),
    }


def export_csv(quest_id: int | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["quest_id", "title", "status", "completions", "issued", "conversion"])
    quests = [qdb.get_quest(quest_id)] if quest_id else qdb.list_quests()
    for q in quests:
        if not q:
            continue
        m = quest_metrics(int(q["id"]))
        w.writerow([q["id"], q.get("title"), q.get("status"), m.get("completions"), m.get("kraftyky_issued"), m.get("conversion")])
    return buf.getvalue()


def participants_table(quest_id: int) -> list[dict]:
    out = []
    for p in qdb.list_participants(quest_id):
        out.append(
            {
                "user_id": p["user_id"],
                "completions": p.get("completions"),
                "reward_sum": p.get("reward_sum"),
                "activated_at": p.get("activated_at"),
                "updated_at": p.get("updated_at"),
                "progress": p.get("progress") or {},
                "last_receipt_at": p.get("last_receipt_at"),
            }
        )
    return out
