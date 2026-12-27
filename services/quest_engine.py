"""Process receipts against published quests (TZ appendix A)."""
from __future__ import annotations

import hashlib
import logging
import math
from datetime import datetime, timedelta
from typing import Any, Callable

from database_functions import quest_engine_db as qdb
from database_functions.client_db import get_user
from database_functions.db import get_connection
from services.quest_audience import user_matches_audience
from services.quest_conditions import (
    apply_receipt_to_progress,
    apply_referral,
    assign_leaf_ids,
    completions_from_progress,
    evaluate_tree,
    walk_leaves,
)
from services.quest_schedule import (
    as_kyiv,
    parse_bound,
    period_key,
    receipt_in_schedule,
)
from utils.kyiv_time import KYIV_TZ, kyiv_now_str, now_kyiv

log = logging.getLogger(__name__)

PayFn = Callable[..., dict]


def _round_bonus(amount: float) -> float:
    return math.floor(float(amount or 0) * 100) / 100


def default_pay(
    *,
    user: dict,
    amount: float,
    op_key: str,
    title: str,
    quest_id: int,
    completion_id: int | None,
    test_mode: bool,
) -> dict:
    if test_mode or amount <= 0:
        return {"status": "ok", "amount_uah": amount, "test": test_mode}
    cid = user.get("poster_client_id")
    if not cid:
        return {"status": "error", "error": "no_poster_client"}
    from database_functions import bonus_ledger_db as ldb
    from services.bonus_ops import apply_bonus_delta

    result = apply_bonus_delta(
        op_key=op_key,
        amount_uah=amount,
        reason=ldb.REASON_QUEST,
        user_id=int(user["user_id"]),
        poster_client_id=int(cid),
        title=title[:80],
        ref_type="quest_completion",
        ref_id=str(completion_id or quest_id),
        meta={"quest_id": quest_id, "completion_id": completion_id},
        create_lot=True,
    )
    if result.get("status") == "ok":
        try:
            from database_functions.client_db import touch_bonus_accrual

            touch_bonus_accrual(int(user["user_id"]))
        except Exception:
            pass
        try:
            from services.wallet_sync import sync_wallets_for_user

            sync_wallets_for_user(int(user["user_id"]), bonus=result.get("balance_after"))
        except Exception:
            pass
    return result


def normalize_receipt_from_poster(tx: dict, *, user_id: int | None, closed_at: datetime | None) -> dict:
    from services import poster

    products = []
    try:
        catalog = {str(p.get("product_id")): p for p in (poster.get_products() or [])}
    except Exception:
        catalog = {}
    for row in tx.get("products") or []:
        pid = str(row.get("product_id") or row.get("id") or "")
        cat = catalog.get(pid) or {}
        try:
            count = float(row.get("num") or row.get("count") or row.get("amount") or 1)
        except (TypeError, ValueError):
            count = 1.0
        raw_sum = row.get("payed_sum") or row.get("product_sum") or row.get("product_price") or 0
        try:
            sum_uah = poster.from_minor(raw_sum)
        except Exception:
            sum_uah = 0.0
        products.append(
            {
                "product_id": pid,
                "category_id": str(cat.get("menu_category_id") or cat.get("category_id") or row.get("category_id") or ""),
                "mod_id": str(row.get("modification_id") or row.get("modificator_id") or ""),
                "count": count if count > 0 else 1.0,
                "sum_uah": round(sum_uah, 2),
                "name": (row.get("product_name") or cat.get("product_name") or pid),
                "is_promo": bool(row.get("is_promo") or row.get("promotion_id")),
            }
        )
    closed = closed_at
    if closed is None:
        raw = tx.get("date_close_date") or tx.get("date_close") or ""
        closed = as_kyiv(str(raw)) or now_kyiv()
    closed = as_kyiv(closed) or now_kyiv()
    payed = poster.from_minor(tx.get("payed_sum"))
    bonus = poster.from_minor(tx.get("payed_bonus") or 0)
    return {
        "transaction_id": str(tx.get("transaction_id") or tx.get("id") or ""),
        "user_id": user_id,
        "poster_client_id": tx.get("client_id"),
        "closed_at": closed.strftime("%Y-%m-%d %H:%M:%S"),
        "closed_dt": closed,
        "spot_id": str(poster.transaction_spot_id(tx) or ""),
        "payed_sum_uah": payed,
        "payed_bonus_uah": bonus,
        "full_sum_uah": round(payed + bonus, 2),
        "discount": {
            "discount": tx.get("discount") or tx.get("discount_sum"),
            "type": tx.get("discount_type") or tx.get("promotion") or "",
        },
        "products": products,
        "raw": {"status": tx.get("status")},
    }


def _discount_allowed(cfg: dict, receipt: dict) -> bool:
    policy = cfg.get("discounts") or {}
    allowed = policy.get("allowed_types")
    dtype = str((receipt.get("discount") or {}).get("type") or "").strip().lower()
    has_discount = bool(dtype) or float((receipt.get("discount") or {}).get("discount") or 0) > 0
    if not has_discount:
        return True
    if allowed is None:
        return True
    allowed_set = {str(x).strip().lower() for x in allowed}
    if "any" in allowed_set:
        return True
    if not dtype:
        return "unknown" in allowed_set
    return dtype in allowed_set


def _ab_group(quest_id: int, user_id: int, cfg: dict) -> str:
    ab = cfg.get("ab_test") or {}
    if not ab.get("enabled"):
        return "treat"
    pct = int(ab.get("control_percent") or 50)
    h = hashlib.sha256(f"{quest_id}:{user_id}".encode()).hexdigest()
    bucket = int(h[:8], 16) % 100
    return "control" if bucket < pct else "treat"


def _personal_end(cfg: dict, activated_at: datetime, global_end: datetime | None) -> str | None:
    days = (cfg.get("schedule") or {}).get("personal_days")
    if not days:
        return global_end.strftime("%Y-%m-%d %H:%M:%S") if global_end else None
    end = activated_at + timedelta(days=int(days))
    if global_end and end > global_end:
        end = global_end
    return end.strftime("%Y-%m-%d %H:%M:%S")


def _quest_open_for_receipt(quest: dict, cfg: dict, closed: datetime) -> tuple[bool, str]:
    status = quest["status"]
    if status not in qdb.PROCESSABLE_STATUSES and status != qdb.STATUS_SCHEDULED:
        if status in {qdb.STATUS_DRAFT, qdb.STATUS_PENDING}:
            return False, "not_published"
    schedule = cfg.get("schedule") or {}
    start = parse_bound(schedule.get("starts_at") or quest.get("published_at"))
    end = parse_bound(schedule.get("ends_at"))
    if start and closed < start:
        return False, "before_start"
    # Delayed receipts after end still count if purchase time was inside (7.1)
    if end and closed >= end:
        return False, "after_end"
    closed_s = closed.strftime("%Y-%m-%d %H:%M:%S")
    if qdb.in_pause_at(int(quest["id"]), closed_s):
        return False, "paused_at_purchase"
    if not receipt_in_schedule(schedule, closed):
        return False, "outside_hours"
    return True, "ok"


def _user_allowed(quest: dict, cfg: dict, user: dict, participant: dict | None, closed: datetime) -> bool:
    if int(user.get("quests_blocked") or 0):
        return False
    if participant and int(participant.get("blocked") or 0):
        return False
    audience = dict(cfg.get("audience") or {})
    if quest["status"] == qdb.STATUS_TESTING:
        audience["testing"] = True
        audience["include_test"] = True
        if not int(user.get("is_test_account") or 0) and not audience.get("test_user_ids"):
            test_ids = {int(x) for x in (audience.get("test_user_ids") or [])}
            if int(user["user_id"]) not in test_ids and not int(user.get("is_test_account") or 0):
                # testing mode: only test accounts unless listed
                if int(user["user_id"]) not in test_ids:
                    return False
    # 6.4 participant who started keeps access
    if participant and (participant.get("activated_at") or float(participant.get("completions") or 0) > 0 or (participant.get("progress") or {})):
        return True
    mode = str(audience.get("mode") or "dynamic")
    if mode == "snapshot":
        if qdb.in_audience_snap(int(quest["id"]), int(user["user_id"])):
            return True
        # 6.9 new users after start
        if audience.get("include_new_after_start", True):
            return user_matches_audience(user, audience, at=closed)
        return False
    if not audience.get("include_new_after_start", True):
        published = parse_bound(quest.get("published_at"))
        joined = parse_bound(user.get("registered_at") or user.get("join_date"))
        if published and joined and joined > published:
            return False
    return user_matches_audience(user, audience, at=closed)


def _reward_amount(cfg: dict, receipt: dict, conditions: dict) -> float:
    reward = cfg.get("reward") or {}
    if str(reward.get("type") or "fixed") == "percent":
        scope = str(reward.get("percent_scope") or "matching")
        mode = str(reward.get("sum_mode") or cfg.get("sum_mode") or "cash")
        if scope == "receipt":
            base = float(receipt.get("full_sum_uah") if mode == "full" else receipt.get("payed_sum_uah") or 0)
        else:
            leaves = walk_leaves(conditions)
            pids: set[str] = set()
            cids: set[str] = set()
            for lf in leaves:
                pids |= {str(x) for x in (lf.get("product_ids") or [])}
                cids |= {str(x) for x in (lf.get("category_ids") or [])}
            base = 0.0
            for line in receipt.get("products") or []:
                pid = str(line.get("product_id") or "")
                cid = str(line.get("category_id") or "")
                if (not pids and not cids) or pid in pids or cid in cids:
                    base += float(line.get("sum_uah") or 0)
            if mode == "cash":
                full = float(receipt.get("full_sum_uah") or 0) or 1.0
                cash = float(receipt.get("payed_sum_uah") or 0)
                base = base * (cash / full)
        pct = float(reward.get("percent") or 0)
        return _round_bonus(base * pct / 100.0)
    return _round_bonus(float(reward.get("amount") or 0))


def _limits_allow(quest: dict, cfg: dict, user_id: int, reward: float, closed: datetime) -> tuple[bool, str]:
    qid = int(quest["id"])
    repeat = str(cfg.get("repeat_mode") or "once")
    pkey = period_key(repeat, closed)
    user_done = qdb.count_completions(qid, user_id=user_id)
    if repeat == "once" and user_done >= 1:
        return False, "once"
    if repeat == "capped":
        cap = int(cfg.get("repeat_cap") or cfg.get("period_limits", {}).get("total") or 1)
        if user_done >= cap:
            return False, "user_cap"
    period_limits = cfg.get("period_limits") or {}
    if repeat in {"daily", "weekly", "monthly"}:
        aliases = {"daily": ("daily", "day"), "weekly": ("weekly", "week"), "monthly": ("monthly", "month")}
        cap = None
        for key in aliases[repeat]:
            if period_limits.get(key) not in (None, ""):
                cap = period_limits.get(key)
                break
        if qdb.count_completions(qid, user_id=user_id, period_key=pkey) >= int(cap or 1):
            return False, "period"
    if period_limits.get("day"):
        day_key = closed.strftime("%Y-%m-%d")
        # day cap stored as period_key day when repeat isn't daily — count by created_at
        n = get_connection().execute(
            """
            SELECT COUNT(*) FROM quest_completions
            WHERE quest_id = ? AND user_id = ? AND status = 'posted' AND substr(created_at,1,10) = ?
            """,
            (qid, int(user_id), day_key),
        ).fetchone()[0]
        # Use receipt day for delayed receipts
        n = get_connection().execute(
            """
            SELECT COUNT(*) FROM quest_completions c
            LEFT JOIN quest_receipts r ON r.transaction_id = c.transaction_id
            WHERE c.quest_id = ? AND c.user_id = ? AND c.status = 'posted'
              AND substr(COALESCE(r.closed_at, c.created_at), 1, 10) = ?
            """,
            (qid, int(user_id), closed.strftime("%Y-%m-%d")),
        ).fetchone()[0]
        if int(n or 0) >= int(period_limits["day"]):
            return False, "day_limit"
    total_cap = cfg.get("global_completions_limit") or period_limits.get("total")
    if total_cap and qdb.count_completions(qid) >= int(total_cap):
        return False, "global_cap"
    per_user_reward = cfg.get("per_user_reward_cap")
    if per_user_reward is not None:
        if qdb.sum_rewards(qid, user_id) + reward > float(per_user_reward) + 1e-9:
            return False, "user_reward_cap"
    budget = cfg.get("budget_uah")
    if budget is not None:
        spent = float(quest.get("budget_spent") or 0)
        if spent + reward > float(budget) + 1e-9:
            return False, "budget"
    return True, "ok"


def _maybe_exhaust(quest: dict, cfg: dict) -> None:
    qid = int(quest["id"])
    budget = cfg.get("budget_uah")
    spent = float(quest.get("budget_spent") or 0)
    exhausted = False
    if budget is not None and spent + 1e-9 >= float(budget):
        exhausted = True
    cap = cfg.get("global_completions_limit")
    if cap and int(quest.get("completions_total") or 0) >= int(cap):
        exhausted = True
    if exhausted and quest["status"] == qdb.STATUS_ACTIVE:
        qdb.update_quest_row(qid, status=qdb.STATUS_LIMIT)
        qdb.write_audit(quest_id=qid, actor_user_id=None, action="limit_exhausted", after={"spent": spent})
    if budget:
        pct = int(spent * 100 / float(budget)) if float(budget) else 0
        alerted = int(quest.get("budget_alert_pct") or 0)
        for threshold in (80, 90, 100):
            if pct >= threshold and alerted < threshold:
                qdb.update_quest_row(qid, budget_alert_pct=threshold)
                qdb.write_audit(
                    quest_id=qid,
                    actor_user_id=None,
                    action="budget_alert",
                    after={"pct": threshold, "spent": spent},
                )
                break


def _antifraud(cfg: dict, participant: dict | None, receipt: dict, quest_id: int, user_id: int) -> tuple[bool, str]:
    anti = cfg.get("antifraud") or {}
    closed = as_kyiv(receipt.get("closed_dt") or receipt.get("closed_at"))
    gap = anti.get("min_gap_minutes")
    if gap and participant and participant.get("last_receipt_at") and closed:
        prev = as_kyiv(participant.get("last_receipt_at"))
        if prev and (closed - prev).total_seconds() < int(gap) * 60:
            return False, "min_gap"
    max_day = anti.get("max_receipts_per_day")
    if max_day and closed:
        day = closed.strftime("%Y-%m-%d")
        n = get_connection().execute(
            """
            SELECT COUNT(*) FROM quest_contributions c
            JOIN quest_receipts r ON r.transaction_id = c.transaction_id
            WHERE c.quest_id = ? AND c.user_id = ? AND substr(r.closed_at,1,10) = ?
            """,
            (int(quest_id), int(user_id), day),
        ).fetchone()[0]
        if int(n or 0) >= int(max_day):
            return False, "max_receipts_day"
    return True, "ok"


def _progress_map(participant: dict | None) -> dict:
    raw = (participant or {}).get("progress") or {}
    return dict(raw.get("leaves") or raw)


def process_receipt(
    receipt: dict,
    *,
    pay_fn: PayFn | None = None,
    notify: bool = True,
    quest_ids: set[int] | None = None,
) -> dict[str, Any]:
    """Idempotent quest processing for one stored/normalized receipt."""
    if not qdb.module_enabled():
        return {"status": "skip", "reason": "module_disabled"}
    tid = str(receipt.get("transaction_id") or "")
    uid = receipt.get("user_id")
    if not tid or not uid:
        return {"status": "skip", "reason": "no_user_or_tid"}
    uid = int(uid)
    user = get_user(uid)
    if not user:
        # Tests may inject users only in quest tables; fall back to minimal dict
        user = {"user_id": uid, "registered": 1}

    closed = as_kyiv(receipt.get("closed_dt") or receipt.get("closed_at")) or now_kyiv()
    receipt = {**receipt, "closed_dt": closed, "closed_at": receipt.get("closed_at") or closed.strftime("%Y-%m-%d %H:%M:%S")}
    qdb.save_receipt(receipt)

    pay_fn = pay_fn or default_pay
    events: list[dict] = []
    quests = [
        q
        for q in qdb.list_quests()
        if q["status"] in qdb.PROCESSABLE_STATUSES or q["status"] == qdb.STATUS_SCHEDULED
    ]
    if quest_ids is not None:
        quests = [q for q in quests if int(q["id"]) in quest_ids]

    pending_completions: list[dict] = []

    for quest in quests:
        qid = int(quest["id"])
        ver = qdb.version_at(qid, receipt["closed_at"])
        cfg = ver.get("config") or quest.get("config") or {}
        version = int(ver.get("version") or quest.get("version") or 1)
        ok, reason = _quest_open_for_receipt(quest, cfg, closed)
        if not ok:
            continue
        if not _discount_allowed(cfg, receipt):
            continue
        participant = qdb.get_participant(qid, uid)
        if not _user_allowed(quest, cfg, user, participant, closed):
            continue
        group = (participant or {}).get("ab_group") or _ab_group(qid, uid, cfg)
        if group == "control":
            qdb.upsert_participant(qid, uid, ab_group="control")
            continue
        mode = str(cfg.get("participation_mode") or "auto")
        if mode == "manual":
            if not participant or not participant.get("activated_at"):
                continue
            act = as_kyiv(participant.get("activated_at"))
            if act and closed < act:
                continue
        if participant and participant.get("personal_ends_at"):
            pend = as_kyiv(participant["personal_ends_at"])
            if pend and closed >= pend:
                continue
        ok_f, why = _antifraud(cfg, participant, receipt, qid, uid)
        if not ok_f:
            qdb.add_suspicion(user_id=uid, quest_id=qid, transaction_id=tid, reason=why)
            continue

        conditions = assign_leaf_ids(cfg.get("conditions") or {"op": "and", "items": []})
        leaves = walk_leaves(conditions)
        leaves_prog = _progress_map(participant)
        for lf in leaves:
            lid = str(lf.get("id"))
            leaves_prog[lid] = apply_receipt_to_progress(leaves_prog.get(lid) or {}, receipt, lf, cfg)
        if not qdb.insert_contribution(
            quest_id=qid, user_id=uid, transaction_id=tid, version=version, payload={"leaves": list(leaves_prog)}
        ):
            # already contributed this receipt
            continue

        # persist progress first
        act_at = (participant or {}).get("activated_at") or (
            receipt["closed_at"] if mode == "auto" else None
        )
        if mode == "auto" and not (participant or {}).get("activated_at"):
            act_at = receipt["closed_at"]
        personal_end = (participant or {}).get("personal_ends_at")
        if act_at and not personal_end:
            personal_end = _personal_end(cfg, as_kyiv(act_at) or closed, parse_bound((cfg.get("schedule") or {}).get("ends_at")))
        qdb.upsert_participant(
            qid,
            uid,
            activated_at=act_at,
            personal_ends_at=personal_end,
            progress={"leaves": leaves_prog},
            last_receipt_at=receipt["closed_at"],
            ab_group=group,
            completions=int((participant or {}).get("completions") or 0),
            reward_sum=float((participant or {}).get("reward_sum") or 0),
        )

        done, _ui = evaluate_tree(conditions, leaves_prog, receipt, cfg)
        if not done:
            continue

        unit_mode = str(cfg.get("unit_mode") or "once_per_receipt")
        leftover = str(cfg.get("repeat_mode") or "once") != "once" and bool(cfg.get("carry_progress", True))
        cycles = 1
        if unit_mode == "per_unit_or_cycle" and len(leaves) == 1:
            cycles, new_leaf = completions_from_progress(leaves_prog[str(leaves[0]["id"])], leaves[0], leftover=leftover)
            cycles = max(1, cycles)
            leaves_prog[str(leaves[0]["id"])] = new_leaf
        elif leftover and len(leaves) == 1:
            _n, new_leaf = completions_from_progress(leaves_prog[str(leaves[0]["id"])], leaves[0], leftover=True)
            leaves_prog[str(leaves[0]["id"])] = new_leaf

        pending_completions.append(
            {
                "quest": quest,
                "cfg": cfg,
                "version": version,
                "cycles": cycles,
                "leaves_prog": leaves_prog,
                "reward": _reward_amount(cfg, receipt, conditions),
            }
        )

    # 8.3 incompatible quests: keep higher reward on the same receipt
    winners = _resolve_incompatible(pending_completions)
    paid_total = 0.0
    titles = []
    for item in winners:
        quest = item["quest"]
        cfg = item["cfg"]
        qid = int(quest["id"])
        reward = float(item["reward"] or 0)
        cycles = int(item["cycles"] or 1)
        for i in range(cycles):
            quest = qdb.get_quest(qid) or quest
            ok_lim, why = _limits_allow(quest, cfg, uid, reward, closed)
            if not ok_lim:
                if why in {"budget", "global_cap"}:
                    _maybe_exhaust(quest, cfg)
                break
            pkey = period_key(str(cfg.get("repeat_mode") or "once"), closed)
            seq = qdb.count_completions(qid, user_id=uid) + 1
            op_key = f"quest:{qid}:user:{uid}:n:{seq}:tx:{tid}:i:{i}"
            if qdb.completion_exists(op_key):
                continue
            cid = qdb.insert_completion(
                op_key=op_key,
                quest_id=qid,
                user_id=uid,
                version=int(item["version"]),
                transaction_id=tid,
                reward_uah=reward,
                period_key=pkey,
            )
            if not cid:
                continue
            test_mode = quest["status"] == qdb.STATUS_TESTING or bool(quest.get("test_mode"))
            pay = pay_fn(
                user=user,
                amount=reward,
                op_key=op_key,
                title=f"Квест: {cfg.get('title') or quest.get('title')}",
                quest_id=qid,
                completion_id=cid,
                test_mode=test_mode,
            )
            if pay.get("status") != "ok":
                log.warning("quest pay failed %s: %s", op_key, pay)
                qdb.mark_completion_failed(op_key)
                continue
            qdb.add_budget_spent(qid, reward)
            part = qdb.get_participant(qid, uid) or {}
            qdb.upsert_participant(
                qid,
                uid,
                progress={"leaves": item["leaves_prog"]},
                completions=int(part.get("completions") or 0) + 1,
                reward_sum=float(part.get("reward_sum") or 0) + reward,
            )
            paid_total += reward
            titles.append(cfg.get("title") or quest.get("title"))
            events.append(
                {
                    "quest_id": qid,
                    "title": cfg.get("title") or quest.get("title"),
                    "reward_uah": reward,
                    "completion_id": cid,
                }
            )
            quest = qdb.get_quest(qid) or quest
            _maybe_exhaust(quest, cfg)

    if events:
        _flag_bursts(uid, tid)
        if notify:
            try:
                from services.quest_notify import queue_completion_notice

                queue_completion_notice(uid, events)
            except Exception:
                log.exception("quest notify")

    return {"status": "ok", "events": events, "paid_uah": paid_total, "titles": titles}


def _resolve_incompatible(items: list[dict]) -> list[dict]:
    if len(items) <= 1:
        return items
    remaining = list(items)
    winners: list[dict] = []
    while remaining:
        remaining.sort(
            key=lambda x: (-float(x.get("reward") or 0), int(x["quest"]["id"]))
        )
        best = remaining.pop(0)
        winners.append(best)
        incompat = {int(x) for x in ((best["cfg"].get("compatibility") or {}).get("incompatible_quest_ids") or [])}
        bid = int(best["quest"]["id"])
        remaining = [
            it
            for it in remaining
            if int(it["quest"]["id"]) not in incompat
            and bid
            not in {int(x) for x in ((it["cfg"].get("compatibility") or {}).get("incompatible_quest_ids") or [])}
        ]
    return winners


def _flag_bursts(user_id: int, tid: str) -> None:
    n = get_connection().execute(
        """
        SELECT COUNT(*) FROM quest_receipts
        WHERE user_id = ? AND processed_at >= datetime('now', '-15 minutes')
        """,
        (int(user_id),),
    ).fetchone()[0]
    if int(n or 0) >= 6:
        qdb.add_suspicion(user_id=user_id, quest_id=None, transaction_id=tid, reason="many_receipts_short_period")


def process_poster_purchase(user_id: int, tx: dict, *, closed_at: datetime | None = None) -> dict:
    receipt = normalize_receipt_from_poster(tx, user_id=user_id, closed_at=closed_at)
    return process_receipt(receipt)


def on_referral_paid(referrer_user_id: int, friend_user_id: int, *, pay_fn: PayFn | None = None) -> dict:
    """Count confirmed referrals toward referral quests (8.6)."""
    events = []
    user = get_user(int(referrer_user_id)) or {"user_id": int(referrer_user_id)}
    now = now_kyiv()
    fake_receipt = {
        "transaction_id": f"ref:{int(friend_user_id)}",
        "user_id": int(referrer_user_id),
        "closed_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "closed_dt": now,
        "spot_id": "",
        "payed_sum_uah": 0,
        "payed_bonus_uah": 0,
        "full_sum_uah": 0,
        "products": [],
        "discount": {},
    }
    for quest in qdb.list_quests():
        if quest["status"] not in {qdb.STATUS_ACTIVE, qdb.STATUS_TESTING}:
            continue
        cfg = quest.get("config") or {}
        conditions = assign_leaf_ids(cfg.get("conditions") or {})
        leaves = [lf for lf in walk_leaves(conditions) if lf.get("type") == "referrals"]
        if not leaves:
            continue
        qid = int(quest["id"])
        participant = qdb.get_participant(qid, int(referrer_user_id))
        if not _user_allowed(quest, cfg, user, participant, now):
            continue
        leaves_prog = _progress_map(participant)
        for lf in walk_leaves(conditions):
            lid = str(lf.get("id"))
            if lf.get("type") == "referrals":
                leaves_prog[lid] = apply_referral(leaves_prog.get(lid) or {}, int(friend_user_id))
            else:
                leaves_prog.setdefault(lid, {})
        qdb.insert_contribution(
            quest_id=qid,
            user_id=int(referrer_user_id),
            transaction_id=fake_receipt["transaction_id"],
            version=int(quest.get("version") or 1),
            payload={"referral": int(friend_user_id)},
        )
        qdb.upsert_participant(
            qid,
            int(referrer_user_id),
            progress={"leaves": leaves_prog},
            activated_at=(participant or {}).get("activated_at") or fake_receipt["closed_at"],
        )
        done, _ = evaluate_tree(conditions, leaves_prog, fake_receipt, cfg)
        if done:
            result = process_receipt(
                {**fake_receipt, "transaction_id": f"refdone:{qid}:{friend_user_id}"},
                pay_fn=pay_fn,
                notify=True,
                quest_ids={qid},
            )
            events.extend(result.get("events") or [])
    return {"status": "ok", "events": events}


def on_receipt_refund(transaction_id: str, *, partial_products: list[dict] | None = None) -> dict:
    """Record refund; do not claw issued quest rewards (7.3). Strip incomplete progress (B.4)."""
    rec = qdb.get_receipt(transaction_id)
    if not rec:
        return {"status": "skip", "reason": "unknown_receipt"}
    kind = "partial" if partial_products else "full"
    qdb.mark_receipt_refund(
        transaction_id,
        {"kind": kind, "products": partial_products or [], "user_id": rec.get("user_id")},
    )
    uid = rec.get("user_id")
    spent_after = False
    if uid:
        # If rewards from this receipt were spent — flag for admin (7.4)
        rows = get_connection().execute(
            "SELECT * FROM quest_completions WHERE transaction_id = ? AND user_id = ?",
            (str(transaction_id), int(uid)),
        ).fetchall()
        user = get_user(int(uid))
        bal = float((user or {}).get("last_known_bonus") or 0)
        issued = sum(float(r["reward_uah"] or 0) for r in rows)
        if issued > 0 and bal + 1e-9 < issued:
            spent_after = True
            qdb.add_suspicion(
                user_id=int(uid),
                quest_id=None,
                transaction_id=str(transaction_id),
                reason="refund_after_spent_reward",
            )
        # Remove this receipt's contribution from incomplete progress
        contribs = get_connection().execute(
            "SELECT * FROM quest_contributions WHERE transaction_id = ? AND user_id = ?",
            (str(transaction_id), int(uid)),
        ).fetchall()
        for c in contribs:
            qid = int(c["quest_id"])
            if qdb.list_completions(qid, int(uid)):
                # completions already issued stay; incomplete leftover still reduced by recompute skip
                pass
            part = qdb.get_participant(qid, int(uid))
            if not part:
                continue
            # Recompute progress from remaining non-refunded receipts
            _recompute_progress(qid, int(uid))
    qdb.write_audit(
        quest_id=None,
        actor_user_id=None,
        action="refund",
        after={"transaction_id": transaction_id, "kind": kind, "spent_after": spent_after},
    )
    return {"status": "ok", "spent_after": spent_after}


def _recompute_progress(quest_id: int, user_id: int) -> None:
    quest = qdb.get_quest(quest_id)
    if not quest:
        return
    cfg = quest.get("config") or {}
    conditions = assign_leaf_ids(cfg.get("conditions") or {})
    leaves = walk_leaves(conditions)
    rows = get_connection().execute(
        """
        SELECT r.* FROM quest_contributions c
        JOIN quest_receipts r ON r.transaction_id = c.transaction_id
        WHERE c.quest_id = ? AND c.user_id = ? AND IFNULL(r.refunded, 0) = 0
        ORDER BY r.closed_at ASC, c.id ASC
        """,
        (int(quest_id), int(user_id)),
    ).fetchall()
    leaves_prog: dict = {}
    for r in rows:
        rec = qdb.get_receipt(r["transaction_id"]) or {}
        rec["closed_dt"] = as_kyiv(rec.get("closed_at"))
        rec["products"] = rec.get("products") or []
        for lf in leaves:
            lid = str(lf.get("id"))
            leaves_prog[lid] = apply_receipt_to_progress(leaves_prog.get(lid) or {}, rec, lf, cfg)
    part = qdb.get_participant(quest_id, user_id) or {}
    qdb.upsert_participant(quest_id, user_id, progress={"leaves": leaves_prog}, completions=int(part.get("completions") or 0))


def activate_quest(user_id: int, quest_id: int) -> dict:
    quest = qdb.get_quest(quest_id)
    if not quest or quest["status"] not in {qdb.STATUS_ACTIVE, qdb.STATUS_TESTING}:
        return {"status": "error", "reason": "not_active"}
    user = get_user(int(user_id))
    if not user:
        return {"status": "error", "reason": "no_user"}
    cfg = quest.get("config") or {}
    if not _user_allowed(quest, cfg, user, qdb.get_participant(quest_id, user_id), now_kyiv()):
        return {"status": "error", "reason": "not_in_audience"}
    now = kyiv_now_str()
    personal = _personal_end(cfg, now_kyiv(), parse_bound((cfg.get("schedule") or {}).get("ends_at")))
    qdb.upsert_participant(
        quest_id,
        int(user_id),
        activated_at=now,
        personal_ends_at=personal,
        ab_group=_ab_group(quest_id, int(user_id), cfg),
    )
    qdb.write_audit(quest_id=quest_id, actor_user_id=int(user_id), action="activate")
    return {"status": "ok", "activated_at": now, "personal_ends_at": personal}


def manual_adjust(
    *,
    quest_id: int,
    user_id: int,
    actor_user_id: int,
    reason: str,
    progress: dict | None = None,
    reward_uah: float | None = None,
    pay_fn: PayFn | None = None,
) -> dict:
    if not (reason or "").strip():
        return {"status": "error", "reason": "reason_required"}
    part = qdb.get_participant(quest_id, user_id) or {}
    before = {"progress": part.get("progress"), "reward_sum": part.get("reward_sum")}
    if progress is not None:
        qdb.upsert_participant(quest_id, user_id, progress=progress)
    paid = 0.0
    if reward_uah:
        user = get_user(user_id) or {"user_id": user_id}
        op_key = f"quest:{quest_id}:manual:{user_id}:{kyiv_now_str()}"
        pay = (pay_fn or default_pay)(
            user=user,
            amount=float(reward_uah),
            op_key=op_key,
            title="Коригування квесту",
            quest_id=quest_id,
            completion_id=None,
            test_mode=False,
        )
        if pay.get("status") == "ok":
            paid = float(reward_uah)
            qdb.insert_completion(
                op_key=op_key,
                quest_id=quest_id,
                user_id=user_id,
                version=int((qdb.get_quest(quest_id) or {}).get("version") or 1),
                transaction_id=None,
                reward_uah=paid,
                period_key="manual",
            )
            qdb.add_budget_spent(quest_id, paid)
    after_part = qdb.get_participant(quest_id, user_id)
    qdb.write_audit(
        quest_id=quest_id,
        actor_user_id=actor_user_id,
        action="manual_adjust",
        reason=reason,
        before=before,
        after={"progress": (after_part or {}).get("progress"), "paid": paid},
    )
    return {"status": "ok", "paid": paid}


def bind_receipt_to_user(transaction_id: str, user_id: int, actor_user_id: int) -> dict:
    rec = qdb.get_receipt(transaction_id)
    if rec and rec.get("user_id") and int(rec["user_id"]) != int(user_id):
        return {"status": "error", "reason": "already_bound"}
    # Also forbid if processed_transactions already linked to another telegram user
    row = get_connection().execute(
        "SELECT telegram_user_id FROM processed_transactions WHERE transaction_id = ?",
        (str(transaction_id),),
    ).fetchone()
    if row and row["telegram_user_id"] and int(row["telegram_user_id"]) != int(user_id):
        return {"status": "error", "reason": "already_bound"}
    if rec:
        qdb.bind_receipt_user(transaction_id, user_id, actor_user_id)
        rec = qdb.get_receipt(transaction_id) or rec
        rec["user_id"] = int(user_id)
        rec["closed_dt"] = as_kyiv(rec.get("closed_at"))
        result = process_receipt(rec)
    else:
        result = {"status": "error", "reason": "receipt_not_found"}
    qdb.write_audit(
        quest_id=None,
        actor_user_id=actor_user_id,
        action="bind_receipt",
        reason="manual_bind",
        after={"transaction_id": transaction_id, "user_id": user_id},
    )
    return result
