"""Process closed Poster receipts: cashback credit + Telegram notify."""
from __future__ import annotations

import html
import json
import logging
import math
from typing import Any

from database_functions.client_db import get_user_by_poster_client_id, touch_bonus_accrual
from database_functions.settings_db import (
    is_transaction_processed,
    mark_transaction_processed,
)
from services import poster
from services.charge_loyalty import (
    get_cashback_percent_for_user,
    on_purchase_closed,
    parse_purchase_datetime,
)

log = logging.getLogger(__name__)


def _products_payload(tx: dict) -> str | None:
    lines = poster.tx_product_lines(tx)
    if not lines:
        return None
    try:
        return json.dumps(lines, ensure_ascii=False)
    except Exception:
        return None


def _spot_name(spot_id: int | None) -> str | None:
    if not spot_id:
        return None
    try:
        for s in poster.get_spots() or []:
            if int(s.get("spot_id") or 0) == int(spot_id):
                return (s.get("spot_name") or "").strip() or None
    except Exception:
        pass
    return None


def _round_bonus(amount: float) -> float:
    """Round down to a kopiyka (per loyalty rules)."""
    return math.floor(amount * 100) / 100


async def process_closed_transaction(transaction_id: str | int, bot=None) -> dict[str, Any]:
    """
    If the receipt is closed and linked to a bot client —
    credit cashback % from cash payment and send a thank-you in Telegram.
    """
    tid = str(transaction_id)
    if is_transaction_processed(tid):
        # Safe resume: cashback ledger may still be pending after a crash
        try:
            from services.bonus_ops import resume_incomplete_ops

            resume_incomplete_ops(limit=20)
        except Exception:
            pass
        return {"status": "skip", "reason": "already_processed"}

    try:
        tx = poster.get_transaction(tid)
    except Exception as exc:
        log.exception("get_transaction %s", tid)
        return {"status": "error", "reason": str(exc)}

    if not tx:
        return {"status": "skip", "reason": "not_found"}

    status = str(tx.get("status") or "")
    if not poster.is_transaction_closed(tx):
        return {"status": "skip", "reason": f"status_{status}"}

    client_id_raw = tx.get("client_id") or 0
    try:
        client_id = int(client_id_raw)
    except (TypeError, ValueError):
        client_id = 0
    if client_id <= 0:
        return {"status": "skip", "reason": "no_client"}

    spot_id = poster.transaction_spot_id(tx)

    user = get_user_by_poster_client_id(client_id)
    if not user:
        # Poster client not linked to this bot — ignore (any spot)
        mark_transaction_processed(
            tid,
            poster_client_id=client_id,
            telegram_user_id=None,
            payed_sum_uah=poster.from_minor(tx.get("payed_sum")),
            bonus_uah=0,
            bonus_spent_uah=poster.from_minor(tx.get("payed_bonus") or 0),
        )
        return {"status": "skip", "reason": "client_not_in_bot", "spot_id": spot_id}

    payed_sum_uah = poster.from_minor(tx.get("payed_sum"))  # cash + card
    bonus_spent_uah = poster.from_minor(tx.get("payed_bonus") or 0)
    percent = get_cashback_percent_for_user(int(user["user_id"]))
    bonuses_blocked = bool(int(user.get("bonuses_blocked") or 0))
    bonus_uah = 0.0 if bonuses_blocked else _round_bonus(payed_sum_uah * percent / 100.0)
    log.info(
        "loyalty tx=%s client_id=%s spot_id=%s payed=%.2f user=%s blocked=%s cashback=%.2f",
        tid,
        client_id,
        spot_id,
        payed_sum_uah,
        user["user_id"],
        bonuses_blocked,
        bonus_uah,
    )

    closed_raw = tx.get("date_close_date") or tx.get("date_close") or ""
    closed_at = None
    if closed_raw:
        closed_at = parse_purchase_datetime(str(closed_raw))

    # Atomic claim — second webhook/cron runner must not double-credit
    claimed = mark_transaction_processed(
        tid,
        poster_client_id=client_id,
        telegram_user_id=int(user["user_id"]),
        payed_sum_uah=payed_sum_uah,
        bonus_uah=bonus_uah,
        bonus_spent_uah=bonus_spent_uah,
        products_json=_products_payload(tx),
        spot_id=spot_id,
        spot_name=_spot_name(spot_id),
        date_close=str(closed_raw)[:19] if closed_raw else None,
    )
    if not claimed:
        return {"status": "skip", "reason": "already_processed"}

    try:
        on_purchase_closed(int(user["user_id"]), payed_sum_uah, closed_at)
    except Exception as exc:
        log.warning("charge credit failed user=%s: %s", user["user_id"], exc)

    quest_events: list[dict] = []
    try:
        from services.quests import on_purchase_for_quests

        quest_events = on_purchase_for_quests(int(user["user_id"]), tx, closed_at=closed_at)
    except Exception as exc:
        log.warning("quests update failed user=%s: %s", user["user_id"], exc)

    try:
        from services.quest_engine import process_poster_purchase

        ctor = process_poster_purchase(int(user["user_id"]), tx, closed_at=closed_at)
        for ev in ctor.get("events") or []:
            quest_events.append(
                {
                    "title": ev.get("title") or "Квест",
                    "reward_uah": ev.get("reward_uah") or 0,
                    "constructor": True,
                    "completed": True,
                }
            )
    except Exception as exc:
        log.warning("quest constructor failed user=%s: %s", user["user_id"], exc)

    try:
        from services.referrals import qualify_referral_on_purchase

        ref_result = qualify_referral_on_purchase(
            int(user["user_id"]),
            payed_sum_uah=payed_sum_uah,
            transaction_id=tid,
            closed_at=closed_at,
        )
        if ref_result.get("status") == "owner_review" and bot is not None:
            from utils.kyiv_time import is_loyalty_quiet_hours

            if is_loyalty_quiet_hours():
                log.info(
                    "quiet hours: skip referral review notify referrer=%s",
                    ref_result.get("referrer_user_id"),
                )
            else:
                try:
                    friend = html.escape(str(ref_result.get("friend_name") or "Друг"))
                    await bot.send_message(
                        int(ref_result["referrer_user_id"]),
                        "⏳ <b>Винагорода на перевірці</b>\n\n"
                        f"Запрошення друга <b>{friend}</b> "
                        "отримано. Нарахування після перевірки адміністратора.",
                        parse_mode="HTML",
                    )
                except Exception as exc:
                    log.info("referral review notify failed: %s", exc)
    except Exception as exc:
        log.warning("referral on purchase failed user=%s: %s", user["user_id"], exc)

    from database_functions import bonus_ledger_db as ldb
    from services.bonus_ops import apply_bonus_delta, record_external_spend

    balance_uah = None
    credit_failed = False

    if bonus_spent_uah > 0:
        try:
            record_external_spend(
                op_key=f"spend:tx:{tid}",
                user_id=int(user["user_id"]),
                poster_client_id=client_id,
                amount_uah=bonus_spent_uah,
                ref_id=tid,
            )
        except Exception as exc:
            log.warning("spend ledger failed tx=%s: %s", tid, exc)

    if bonus_uah > 0:
        result = apply_bonus_delta(
            op_key=f"cashback:tx:{tid}",
            amount_uah=bonus_uah,
            reason=ldb.REASON_CASHBACK,
            user_id=int(user["user_id"]),
            poster_client_id=client_id,
            title=ldb.REASON_TITLES_UK[ldb.REASON_CASHBACK],
            ref_type="transaction",
            ref_id=tid,
            meta={"percent": percent, "payed_sum_uah": payed_sum_uah},
            create_lot=True,
        )
        if result.get("status") == "ok":
            touch_bonus_accrual(int(user["user_id"]))
            balance_uah = result.get("balance_after")
        else:
            credit_failed = True
            log.error("cashback ledger failed tx=%s: %s", tid, result)

    if balance_uah is None and (bonus_spent_uah > 0 or quest_events or credit_failed):
        try:
            balance_uah = poster.get_client_bonus_uah(client_id)
        except Exception:
            pass

    # Refresh Apple / Google Wallet when balance changed (spend and/or credit)
    if bonus_uah > 0 or bonus_spent_uah > 0:
        try:
            from services.wallet_sync import sync_wallets_for_user_async

            await sync_wallets_for_user_async(
                int(user["user_id"]),
                bonus=balance_uah if balance_uah is not None else None,
            )
        except Exception as exc:
            log.warning("wallet sync failed user=%s: %s", user["user_id"], exc)

    if credit_failed:
        return {"status": "error", "reason": "bonus_failed"}

    if bot is not None:
        from utils.kyiv_time import is_loyalty_quiet_hours

        quiet = is_loyalty_quiet_hours()
        if quiet:
            log.info(
                "quiet hours: skip cashback notify user=%s bonus=%s",
                user["user_id"],
                bonus_uah,
            )
        else:
            try:
                await _send_thanks(
                    bot,
                    telegram_id=int(user["user_id"]),
                    name=user.get("display_name") or user.get("user_first_name") or "",
                    payed_sum_uah=payed_sum_uah,
                    bonus_uah=bonus_uah,
                    percent=percent,
                    balance_uah=balance_uah,
                )
            except Exception as exc:
                log.warning("telegram notify failed user=%s: %s", user["user_id"], exc)
        ctor_done = [ev for ev in quest_events if ev.get("constructor") and ev.get("completed")]
        other_done = [ev for ev in quest_events if not ev.get("constructor") and ev.get("completed")]
        if ctor_done:
            total = sum(float(ev.get("reward_uah") or 0) for ev in ctor_done)
            titles = ", ".join(str(ev.get("title") or "Квест") for ev in ctor_done)
            text = (
                f"🎯 <b>Виконано: {titles}</b>\n\n"
                f"Нараховано <b>+{total:g}</b> Крафтиків. Вони вже на балансі."
            )
            try:
                from keyboards.client_keyboards import get_open_card_inline

                await bot.send_message(
                    int(user["user_id"]),
                    text,
                    parse_mode="HTML",
                    reply_markup=get_open_card_inline(),
                )
            except Exception as exc:
                log.info("quest notify failed: %s", exc)
        if not quiet:
            for ev in other_done:
                reward = float(ev.get("reward_uah") or 0)
                title = ev.get("title") or "Квест"
                if ev.get("symbolic") and reward <= 0:
                    text = f"🏅 <b>{title}</b>\n\nВідзнаку додано в розділ «Квести»."
                elif reward > 0:
                    text = (
                        f"🎯 <b>{title}</b>\n\n"
                        f"Нараховано <b>+{reward:g}</b>."
                    )
                else:
                    continue
                try:
                    from keyboards.client_keyboards import get_open_card_inline

                    await bot.send_message(
                        int(user["user_id"]),
                        text,
                        parse_mode="HTML",
                        reply_markup=get_open_card_inline(),
                    )
                except Exception as exc:
                    log.info("quest notify failed: %s", exc)

    return {
        "status": "ok",
        "transaction_id": tid,
        "client_id": client_id,
        "spot_id": spot_id,
        "telegram_user_id": int(user["user_id"]),
        "payed_sum_uah": payed_sum_uah,
        "bonus_uah": bonus_uah,
        "balance_uah": balance_uah,
        "quest_events": quest_events,
    }


async def _send_thanks(
    bot,
    *,
    telegram_id: int,
    name: str,
    payed_sum_uah: float,
    bonus_uah: float,
    percent: float,
    balance_uah: float | None,
) -> None:
    from keyboards.client_keyboards import get_open_card_inline

    safe_name = html.escape((name or "").strip())
    who = f", {safe_name}" if safe_name else ""
    inline = get_open_card_inline()
    mini_line = (
        "\n\nВідкрий <b>цифрову картку</b> в мініапі — баланс і штрихкод завжди під рукою 👇"
        if inline
        else ""
    )
    if bonus_uah > 0:
        balance_line = ""
        if balance_uah is not None:
            balance_line = f"\nЗагальний баланс: <b>{balance_uah:g}</b>."
        text = (
            f"☕ Дякуємо за замовлення{who}!\n\n"
            f"Сума покупки: <b>{payed_sum_uah:g} грн</b>\n"
            f"Нараховано кешбек {percent:g}%: <b>+{bonus_uah:g}</b>."
            f"{balance_line}"
            f"{mini_line}\n\n"
            "Гарного дня від Крафт Кава 🤎"
        )
    else:
        text = (
            f"☕ Дякуємо за замовлення{who}!\n\n"
            f"Сума покупки: <b>{payed_sum_uah:g} грн</b>\n"
            "Чекаємо знову в Крафт Кава!"
            f"{mini_line}"
        )
    await bot.send_message(
        telegram_id,
        text,
        parse_mode="HTML",
        reply_markup=inline,
    )
