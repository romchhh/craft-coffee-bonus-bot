"""Referral program: invites, purchase qualification, deferred credit."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from config import (
    BOT_USERNAME,
    REFERRAL_BONUS_UAH,
    REFERRAL_DAILY_AUTO_LIMIT,
    REFERRAL_INVITE_TTL_DAYS,
    REFERRAL_MIN_CASH_UAH,
    REFERRAL_PURCHASE_WINDOW_DAYS,
    REFERRAL_REWARD_VALID_DAYS,
)
from database_functions import referrals_db as rdb
from database_functions.client_db import (
    clear_referral_bonus_paid,
    get_user,
    mark_referral_bonus_paid,
    set_referred_by_sticky,
    touch_bonus_accrual,
)
from database_functions.settings_db import get_referral_bonus_uah
from services import poster
from utils.kyiv_time import KYIV_TZ, kyiv_now_str, now_kyiv

log = logging.getLogger(__name__)


def referral_link_for(telegram_user_id: int) -> str:
    username = (BOT_USERNAME or "").strip().lstrip("@")
    if not username:
        return ""
    return f"https://t.me/{username}?start=ref_{int(telegram_user_id)}"


def current_terms() -> dict[str, Any]:
    return {
        "amount_uah": get_referral_bonus_uah(),
        "min_cash_uah": REFERRAL_MIN_CASH_UAH,
        "purchase_window_days": REFERRAL_PURCHASE_WINDOW_DAYS,
        "invite_ttl_days": REFERRAL_INVITE_TTL_DAYS,
        "reward_valid_days": REFERRAL_REWARD_VALID_DAYS,
        "daily_auto_limit": REFERRAL_DAILY_AUTO_LIMIT,
    }


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    for fmt, n in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:n], fmt).replace(tzinfo=KYIV_TZ)
        except ValueError:
            continue
    return None


def _friend_name(user_id: int) -> str:
    user = get_user(user_id) or {}
    return (user.get("display_name") or user.get("user_first_name") or "Друг").strip() or "Друг"


def next_kyiv_midnight(after: datetime | None = None) -> datetime:
    at = after or now_kyiv()
    if at.tzinfo is None:
        at = at.replace(tzinfo=KYIV_TZ)
    nxt = (at + timedelta(days=1)).date()
    return datetime(nxt.year, nxt.month, nxt.day, tzinfo=KYIV_TZ)


def remember_referral_click(friend_user_id: int, referrer_user_id: int) -> bool:
    """Lock first referrer (pending-invite TTL from config)."""
    if int(friend_user_id) == int(referrer_user_id):
        return False
    friend = get_user(friend_user_id)
    if friend and friend.get("registered"):
        return False
    referrer = get_user(referrer_user_id)
    if not referrer or not referrer.get("registered"):
        return False
    return set_referred_by_sticky(
        friend_user_id,
        referrer_user_id,
        ttl_days=REFERRAL_INVITE_TTL_DAYS,
    )


def bind_referrer_on_registration(new_user_id: int, referred_by: int | None) -> bool:
    """Create referral row after registration; terms are snapshotted."""
    if rdb.get_by_friend(new_user_id):
        return False

    new_user = get_user(new_user_id)
    if not new_user or not new_user.get("registered"):
        return False

    sticky = new_user.get("referred_by_user_id")
    if sticky:
        referred_by = int(sticky)
    elif referred_by and int(referred_by) != int(new_user_id):
        set_referred_by_sticky(
            new_user_id,
            int(referred_by),
            ttl_days=REFERRAL_INVITE_TTL_DAYS,
        )
        referred_by = (get_user(new_user_id) or {}).get("referred_by_user_id")
    else:
        return False

    if not referred_by or int(referred_by) == int(new_user_id):
        return False

    referrer = get_user(referred_by)
    if not referrer or not referrer.get("registered"):
        return False

    terms = current_terms()
    amount = float(terms["amount_uah"] or REFERRAL_BONUS_UAH)
    rdb.create_referral(
        friend_user_id=int(new_user_id),
        referrer_user_id=int(referred_by),
        click_at=new_user.get("referral_click_at"),
        registered_at=kyiv_now_str(),
        terms=terms,
        amount_uah=amount,
    )
    return True


def _terms_of(ref: dict) -> dict[str, Any]:
    terms = dict(ref.get("terms") or {})
    terms.setdefault("amount_uah", ref.get("amount_uah") or get_referral_bonus_uah())
    terms.setdefault("min_cash_uah", REFERRAL_MIN_CASH_UAH)
    terms.setdefault("purchase_window_days", REFERRAL_PURCHASE_WINDOW_DAYS)
    terms.setdefault("daily_auto_limit", REFERRAL_DAILY_AUTO_LIMIT)
    terms.setdefault("reward_valid_days", REFERRAL_REWARD_VALID_DAYS)
    return terms


def _within_purchase_window(ref: dict, at: datetime) -> bool:
    start = _parse_dt(ref.get("registered_at"))
    if not start:
        return False
    days = int(_terms_of(ref)["purchase_window_days"])
    return start <= at < start + timedelta(days=days)


def qualify_referral_on_purchase(
    friend_user_id: int,
    *,
    payed_sum_uah: float,
    transaction_id: str,
    closed_at: datetime | None = None,
) -> dict[str, Any]:
    """
    Qualify after friend's purchase (>= min cash within window).
    Credit is granted separately after the next Kyiv midnight.
    """
    ref = rdb.get_by_friend(friend_user_id)
    if not ref:
        user = get_user(friend_user_id)
        if user and user.get("referred_by_user_id") and not user.get("referral_bonus_paid"):
            bind_referrer_on_registration(int(friend_user_id), int(user["referred_by_user_id"]))
            ref = rdb.get_by_friend(friend_user_id)
    if not ref:
        return {"status": "skip", "reason": "no_referral"}

    if ref["status"] in (rdb.STATUS_PAID, rdb.STATUS_PENDING_GRANT, rdb.STATUS_OWNER_REVIEW):
        return {"status": "skip", "reason": f"already_{ref['status']}"}
    if ref["status"] not in (rdb.STATUS_BOUND, rdb.STATUS_REVERSED):
        return {"status": "skip", "reason": f"status_{ref['status']}"}

    at = closed_at or now_kyiv()
    if at.tzinfo is None:
        at = at.replace(tzinfo=KYIV_TZ)

    if not _within_purchase_window(ref, at):
        rdb.update_referral(int(friend_user_id), status=rdb.STATUS_EXPIRED)
        return {"status": "skip", "reason": "window_expired"}

    terms = _terms_of(ref)
    min_cash = float(terms["min_cash_uah"])
    if float(payed_sum_uah or 0) + 1e-9 < min_cash:
        return {"status": "skip", "reason": "below_min_cash", "min_cash": min_cash}

    daily = rdb.count_referrer_success_on_day(
        int(ref["referrer_user_id"]),
        at.strftime("%Y-%m-%d"),
    )
    limit = int(terms["daily_auto_limit"])
    amount = float(terms["amount_uah"])
    if daily >= limit:
        status = rdb.STATUS_OWNER_REVIEW
        available_at = None
    else:
        status = rdb.STATUS_PENDING_GRANT
        available_at = next_kyiv_midnight(at).strftime("%Y-%m-%d %H:%M:%S")

    rdb.update_referral(
        int(friend_user_id),
        status=status,
        amount_uah=amount,
        qualifying_tx_id=str(transaction_id),
        qualifying_payed_sum_uah=float(payed_sum_uah),
        qualified_at=at.strftime("%Y-%m-%d %H:%M:%S"),
        available_at=available_at,
        reversed_at=None,
    )
    return {
        "status": status,
        "amount_uah": amount,
        "referrer_user_id": int(ref["referrer_user_id"]),
        "available_at": available_at,
        "friend_name": _friend_name(int(friend_user_id)),
    }


def grant_pending_referral(ref: dict) -> dict[str, Any]:
    if ref.get("status") != rdb.STATUS_PENDING_GRANT:
        return {"status": "skip", "reason": "not_pending"}

    referrer = get_user(ref["referrer_user_id"])
    if not referrer or not referrer.get("poster_client_id"):
        return {"status": "error", "reason": "no_referrer_poster"}
    if int(referrer.get("bonuses_blocked") or 0):
        log.info(
            "referral grant skipped — referrer blocked user=%s",
            referrer.get("user_id"),
        )
        return {"status": "skip", "reason": "referrer_blocked"}

    amount = float(ref.get("amount_uah") or 0)
    friend_id = int(ref["friend_user_id"])
    now = now_kyiv()
    valid_days = int(_terms_of(ref)["reward_valid_days"])
    granted_at = now.strftime("%Y-%m-%d %H:%M:%S")
    expires_at = (now + timedelta(days=valid_days)).strftime("%Y-%m-%d %H:%M:%S")

    if amount > 0:
        from database_functions import bonus_ledger_db as ldb
        from services.bonus_ops import apply_bonus_delta

        result = apply_bonus_delta(
            op_key=f"referral:friend:{friend_id}",
            amount_uah=amount,
            reason=ldb.REASON_REFERRAL,
            user_id=int(referrer["user_id"]),
            poster_client_id=int(referrer["poster_client_id"]),
            title=ldb.REASON_TITLES_UK[ldb.REASON_REFERRAL],
            ref_type="referral_friend",
            ref_id=str(friend_id),
            meta={"expires_at": expires_at, "create_lot": True},
            expires_at=expires_at,
            create_lot=True,
        )
        if result.get("status") != "ok":
            log.warning("referral grant failed friend=%s: %s", friend_id, result)
            return {"status": "error", "reason": result.get("error") or "bonus_failed"}
        touch_bonus_accrual(int(referrer["user_id"]))
        try:
            from services.wallet_sync import sync_wallets_for_user

            sync_wallets_for_user(int(referrer["user_id"]), bonus=result.get("balance_after"))
        except Exception:
            pass

    rdb.update_referral(
        friend_id,
        status=rdb.STATUS_PAID,
        granted_at=granted_at,
        expires_at=expires_at,
    )
    mark_referral_bonus_paid(friend_id)
    try:
        from services.quest_engine import on_referral_paid

        on_referral_paid(int(ref["referrer_user_id"]), friend_id)
    except Exception:
        log.exception("quest referral progress friend=%s", friend_id)
    return {
        "status": "ok",
        "amount_uah": amount,
        "referrer_user_id": int(ref["referrer_user_id"]),
        "friend_name": _friend_name(friend_id),
        "expires_at": expires_at,
    }


async def process_due_referral_grants(bot=None) -> dict[str, Any]:
    now_str = now_kyiv().strftime("%Y-%m-%d %H:%M:%S")
    pending = rdb.list_pending_grants(now_str)
    report: dict[str, Any] = {"checked": len(pending), "granted": [], "errors": []}

    for ref in pending:
        result = grant_pending_referral(ref)
        if result.get("status") == "ok":
            report["granted"].append(result)
            if bot is not None and float(result.get("amount_uah") or 0) > 0:
                from utils.kyiv_time import is_loyalty_quiet_hours

                # Midnight grants are the main night-time noise — skip push in quiet hours
                # (credit already on balance). Daytime grants still notify.
                if is_loyalty_quiet_hours():
                    log.info(
                        "quiet hours: skip referral grant notify referrer=%s amount=%s",
                        result.get("referrer_user_id"),
                        result.get("amount_uah"),
                    )
                else:
                    try:
                        from Content.texts import get_referral_bonus_notification
                        from keyboards.client_keyboards import get_open_card_inline

                        await bot.send_message(
                            int(result["referrer_user_id"]),
                            get_referral_bonus_notification(
                                result.get("friend_name") or "Друг",
                                float(result["amount_uah"]),
                            ),
                            parse_mode="HTML",
                            reply_markup=get_open_card_inline(),
                        )
                    except Exception as exc:
                        log.info("referral grant notify failed: %s", exc)
        elif result.get("status") == "error":
            report["errors"].append(result)
    return report


def approve_owner_review(referral_id: int) -> dict[str, Any]:
    ref = rdb.get_by_id(referral_id)
    if not ref or ref.get("status") != rdb.STATUS_OWNER_REVIEW:
        return {"status": "skip", "reason": "not_in_review"}
    available_at = next_kyiv_midnight(now_kyiv()).strftime("%Y-%m-%d %H:%M:%S")
    rdb.update_referral(
        int(ref["friend_user_id"]),
        status=rdb.STATUS_PENDING_GRANT,
        available_at=available_at,
    )
    return {
        "status": "ok",
        "friend_user_id": int(ref["friend_user_id"]),
        "available_at": available_at,
    }


def _claw_unused_referral_reward(
    ref: dict,
    *,
    reason: str,
    op_prefix: str,
) -> dict[str, Any]:
    """Debit only unused lot remainder, never below Poster balance (no negatives).

    Product rule: once a friend made the qualifying purchase and reward was spent
    by the referrer, we do not push the referrer into minus. Unsubscribe/mailing
    never calls this — only refund/expire paths do.
    """
    from database_functions import bonus_ledger_db as ldb
    from services.bonus_ops import apply_bonus_delta

    friend_id = int(ref["friend_user_id"])
    referrer = get_user(ref["referrer_user_id"])
    if not referrer or not referrer.get("poster_client_id"):
        return {"clawed_uah": 0.0, "status": "skip", "reason": "no_referrer"}

    ledger = ldb.get_by_op_key(f"referral:friend:{friend_id}")
    remaining = (
        ldb.get_lot_remaining_for_ledger(int(ledger["id"]))
        if ledger
        else float(ref.get("amount_uah") or 0)
    )
    remaining = round(float(remaining or 0), 2)
    if remaining <= 0:
        if ledger:
            ldb.close_lot_for_ledger(int(ledger["id"]))
        return {"clawed_uah": 0.0, "status": "ok", "reason": "already_spent"}

    cid = int(referrer["poster_client_id"])
    try:
        from services.bonus_ops import _repair_negative_balance
        from services.poster_client_cache import invalidate_client

        invalidate_client(cid)
        bal = float(poster.get_client_bonus_uah(cid) or 0)
        # Heal accounts already driven below 0 by older expire/reverse bugs.
        if bal < -0.005:
            fixed = _repair_negative_balance(
                cid, bal, op_key=f"repair_neg:{op_prefix}:friend:{friend_id}"
            )
            bal = float(fixed if fixed is not None else 0)
    except Exception as exc:
        log.warning("referral claw balance read failed friend=%s: %s", friend_id, exc)
        return {"clawed_uah": 0.0, "status": "error", "error": str(exc)}

    claw = round(min(remaining, max(0.0, bal)), 2)
    if claw <= 0:
        if ledger:
            ldb.close_lot_for_ledger(int(ledger["id"]))
        return {
            "clawed_uah": 0.0,
            "status": "ok",
            "reason": "balance_already_zero",
            "remaining_lot": remaining,
        }

    result = apply_bonus_delta(
        op_key=f"{op_prefix}:friend:{friend_id}",
        amount_uah=-claw,
        reason=reason,
        user_id=int(referrer["user_id"]),
        poster_client_id=cid,
        title=ldb.REASON_TITLES_UK.get(reason, reason),
        ref_type="referral_friend",
        ref_id=str(friend_id),
        meta={"lot_remaining": remaining, "clawed": claw, "balance_before": bal},
    )
    if result.get("status") != "ok":
        return {
            "clawed_uah": 0.0,
            "status": "error",
            "error": result.get("error") or "fail",
        }
    # Actual debit may be floored to available balance (never below 0).
    clawed = abs(round(float(result.get("amount_uah") or 0), 2))
    if ledger:
        ldb.close_lot_for_ledger(int(ledger["id"]))
    try:
        from services.wallet_sync import sync_wallets_for_user

        sync_wallets_for_user(
            int(referrer["user_id"]), bonus=result.get("balance_after")
        )
    except Exception:
        pass
    return {
        "clawed_uah": clawed,
        "status": "ok",
        "floored": bool(result.get("floored")),
        "balance_after": result.get("balance_after"),
        "lot_remaining_before": remaining,
    }


def reverse_referral_for_tx(
    transaction_id: str,
    *,
    payed_sum_uah: float | None = None,
) -> list[dict]:
    """Claw back unused reward if the qualifying receipt no longer meets conditions.

    Never debits more than lot remainder or live Poster balance (avoids minus).
    """
    from database_functions import bonus_ledger_db as ldb

    results = []
    for ref in rdb.list_by_qualifying_tx(str(transaction_id)):
        if ref["status"] not in (
            rdb.STATUS_PAID,
            rdb.STATUS_PENDING_GRANT,
            rdb.STATUS_OWNER_REVIEW,
        ):
            continue

        min_cash = float(_terms_of(ref)["min_cash_uah"])
        if payed_sum_uah is not None and float(payed_sum_uah) + 1e-9 >= min_cash:
            results.append({"friend_user_id": ref["friend_user_id"], "status": "still_ok"})
            continue

        clawed = 0.0
        claw_meta: dict[str, Any] = {}
        if ref["status"] == rdb.STATUS_PAID:
            claw_meta = _claw_unused_referral_reward(
                ref,
                reason=ldb.REASON_REFERRAL_REVERSE,
                op_prefix="referral_reverse",
            )
            clawed = float(claw_meta.get("clawed_uah") or 0)
            if claw_meta.get("status") == "error":
                log.warning(
                    "referral clawback failed friend=%s: %s",
                    ref["friend_user_id"],
                    claw_meta.get("error"),
                )

        clear_referral_bonus_paid(int(ref["friend_user_id"]))
        rdb.update_referral(
            int(ref["friend_user_id"]),
            status=rdb.STATUS_REVERSED,
            qualifying_tx_id=None,
            qualifying_payed_sum_uah=None,
            qualified_at=None,
            available_at=None,
            granted_at=None,
            expires_at=None,
            reversed_at=kyiv_now_str(),
        )
        results.append(
            {
                "friend_user_id": ref["friend_user_id"],
                "status": "reversed",
                "clawed_uah": clawed,
                **{k: v for k, v in claw_meta.items() if k not in {"clawed_uah", "status"}},
            }
        )
    return results


def review_transaction_for_referral(transaction_id: str) -> dict[str, Any]:
    tid = str(transaction_id)
    if not rdb.list_by_qualifying_tx(tid):
        return {"status": "skip", "reason": "no_referral_tx"}
    try:
        tx = poster.get_transaction(tid)
    except Exception as exc:
        return {"status": "error", "reason": str(exc)}
    if not tx or not poster.is_transaction_closed(tx):
        return {"status": "reversed", "results": reverse_referral_for_tx(tid)}
    payed = poster.from_minor(tx.get("payed_sum"))
    return {"status": "checked", "results": reverse_referral_for_tx(tid, payed_sum_uah=payed)}


def expire_stale_bound() -> int:
    now = now_kyiv()
    n = 0
    for ref in rdb.list_by_status(rdb.STATUS_BOUND):
        if not _within_purchase_window(ref, now):
            rdb.update_referral(int(ref["friend_user_id"]), status=rdb.STATUS_EXPIRED)
            n += 1
    return n


def expire_paid_referral_rewards() -> dict[str, Any]:
    """Claw back only the unused remainder of each expired referral lot (never below 0)."""
    from database_functions import bonus_ledger_db as ldb

    now_str = now_kyiv().strftime("%Y-%m-%d %H:%M:%S")
    report: dict[str, Any] = {"checked": 0, "expired": [], "errors": []}
    for ref in rdb.list_paid_expired(now_str):
        report["checked"] += 1
        friend_id = int(ref["friend_user_id"])
        claw_meta = _claw_unused_referral_reward(
            ref,
            reason=ldb.REASON_REFERRAL_EXPIRE,
            op_prefix="referral_expire",
        )
        if claw_meta.get("status") == "error":
            report["errors"].append(
                {
                    "friend_user_id": friend_id,
                    "error": claw_meta.get("error") or "fail",
                }
            )
            continue
        rdb.update_referral(
            friend_id,
            status=rdb.STATUS_EXPIRED,
            reversed_at=kyiv_now_str(),
        )
        report["expired"].append(
            {
                "friend_user_id": friend_id,
                "referrer_user_id": int(ref["referrer_user_id"]),
                "clawed_uah": float(claw_meta.get("clawed_uah") or 0),
                "reason": claw_meta.get("reason"),
            }
        )
    return report


def referral_ui_payload(user_id: int) -> dict[str, Any]:
    user = get_user(user_id) or {}
    can_invite = bool(user.get("registered"))
    stats = rdb.referrer_stats(int(user_id))
    terms = current_terms()
    amount = float(terms["amount_uah"])
    min_cash = float(terms["min_cash_uah"])
    window = int(terms["purchase_window_days"])
    return {
        "referral_bonus_uah": amount,
        "referral_min_cash_uah": min_cash,
        "referral_link": referral_link_for(int(user_id)) if can_invite else "",
        "referral_can_invite": can_invite,
        "referrals_count": int(stats["paid"]),
        "referrals_registered": int(stats["registered_friends"]),
        "referrals_successful": int(stats["successful"]),
        "referrals_earned_uah": float(stats["earned_uah"]),
        "referrals_owner_review": int(stats["owner_review"]),
        "referral_hint": (
            f"1) Поділись посиланням. "
            f"2) Друг реєструється за ним. "
            f"3) Друг робить покупку від {min_cash:g} грн (протягом {window} днів). "
            f"4) Тобі +{amount:g} — на баланс наступного дня о 00:00 (Київ). "
            f"Винагорода дійсна {int(terms['reward_valid_days'])} днів."
        ),
        "referral_window_days": window,
        "referral_reward_valid_days": int(terms["reward_valid_days"]),
    }
