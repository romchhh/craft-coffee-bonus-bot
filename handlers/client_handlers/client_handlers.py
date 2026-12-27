from __future__ import annotations

import asyncio
import html
import logging

from aiogram import Router, types, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, ReplyKeyboardRemove

from main import bot
from config import WEBAPP_URL, administrators
from database_functions.settings_db import get_welcome_bonus_uah
from keyboards.client_keyboards import (
    get_start_keyboard,
    get_phone_keyboard,
    get_open_card_inline,
    get_manager_keyboard,
    get_info_keyboard,
    get_about_keyboard,
    set_webapp_menu,
    set_chat_webapp_menu,
)
from Content.texts import (
    get_registration_welcome,
    get_need_card_first,
    get_ask_name,
    get_ask_phone,
    get_registration_done,
    get_already_registered,
    get_about_text,
    get_faq_text,
    get_manager_text,
    get_info_text,
)
from database_functions.admin_db import get_all_admin_ids
from database_functions.client_db import (
    check_user,
    add_user,
    update_user_activity,
    is_registered,
    get_user,
    get_user_by_poster_client_id,
    save_registration,
    is_mailing_opted_out,
    set_mailing_opt_out,
    touch_bonus_accrual,
    welcome_already_given,
)
from database_functions.create_dbs import create_dbs
from database_functions.links_db import increment_link_count
from states.client_states import Registration
from services import poster
from utils.filters import IsAdmin, NotRegistered
from services.barcode_image import render_card_barcode_png

log = logging.getLogger(__name__)
router = Router()


class LoyaltyCardError(Exception):
    def __init__(self, user_message: str, *, cause: BaseException | None = None):
        super().__init__(user_message)
        self.user_message = user_message
        self.cause = cause


class PosterClientBoundError(LoyaltyCardError):
    def __init__(self, *, poster_client_id: int, owner_telegram_id: int, phone: str):
        super().__init__(
            "Цей номер уже прив’язаний до іншого Telegram-акаунта.\n"
            "Якщо це твоя картка — напиши в підтримку, адміністратор допоможе."
        )
        self.poster_client_id = poster_client_id
        self.owner_telegram_id = owner_telegram_id
        self.phone = phone


def _reg_error_text(exc: BaseException) -> str:
    if isinstance(exc, LoyaltyCardError):
        return exc.user_message
    return (
        "Не вдалося оформити картку. Спробуй ще раз за хвилину "
        "або напиши в підтримку."
    )


def _html_name(name: str | None) -> str:
    return html.escape((name or "").strip())


async def _notify_admins_rebinding(
    *,
    requester_id: int,
    requester_name: str,
    phone: str,
    poster_client_id: int,
    owner_telegram_id: int,
) -> None:
    text = (
        "⚠️ <b>Спроба прив’язати чужу картку</b>\n\n"
        f"Telegram: <code>{requester_id}</code> ({_html_name(requester_name) or '—'})\n"
        f"Телефон: <code>{html.escape(phone)}</code>\n"
        f"Poster client_id: <code>{poster_client_id}</code>\n"
        f"Вже прив’язано до Telegram: <code>{owner_telegram_id}</code>"
    )
    admin_ids: set[int] = set()
    for x in administrators or []:
        try:
            admin_ids.add(int(x))
        except (TypeError, ValueError):
            pass
    try:
        for x in get_all_admin_ids() or []:
            admin_ids.add(int(x))
    except Exception:
        pass
    for aid in admin_ids:
        try:
            await bot.send_message(aid, text, parse_mode="HTML")
        except Exception as exc:
            log.info("admin rebind notify failed admin=%s: %s", aid, exc)


async def _ensure_user(message: types.Message) -> None:
    user = message.from_user
    if not check_user(user.id):
        add_user(user.id, user.username, user.first_name, user.last_name, user.language_code)
    update_user_activity(user.id)


@router.message(CommandStart())
async def start_command(message: types.Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    args = message.text.split()

    ref_link = None
    referred_by: int | None = None
    if len(args) > 1:
        payload = args[1]
        if payload.startswith("linktowatch_"):
            try:
                ref_link = int(payload.split("_")[1])
                if not check_user(user.id):
                    increment_link_count(ref_link)
            except (ValueError, IndexError):
                pass
        elif payload.startswith("ref_"):
            try:
                rid = int(payload[4:])
                if rid != user.id:
                    referred_by = rid
            except ValueError:
                pass

    if not check_user(user.id):
        add_user(user.id, user.username, user.first_name, user.last_name, user.language_code, ref_link)
    update_user_activity(user.id)
    if referred_by and not is_registered(user.id):
        from services.referrals import remember_referral_click

        remember_referral_click(user.id, referred_by)
        db_u = get_user(user.id)
        sticky = (db_u or {}).get("referred_by_user_id") or referred_by
        await state.update_data(referred_by=int(sticky))

    if is_registered(user.id):
        await set_chat_webapp_menu(bot, user.id, registered=True)
        db_user = get_user(user.id)
        name = (db_user or {}).get("display_name") or user.first_name
        await message.answer(
            get_already_registered(name),
            parse_mode="HTML",
            reply_markup=get_start_keyboard(user.id, registered=True),
        )
        inline = get_open_card_inline()
        if inline:
            await message.answer("Твоя цифрова картка 👇", reply_markup=inline)
        return

    await set_chat_webapp_menu(bot, user.id, registered=False)
    await message.answer(
        get_registration_welcome(user.first_name),
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )
    await message.answer(get_ask_name(), parse_mode="HTML")
    await state.set_state(Registration.name)


async def _prompt_need_card(message: types.Message) -> None:
    await message.answer(
        get_need_card_first(),
        parse_mode="HTML",
        reply_markup=get_start_keyboard(message.from_user.id, registered=False),
    )


@router.message(F.text == "✅ Оформити картку")
async def register_card_button(message: types.Message, state: FSMContext):
    prev = await state.get_data()
    referred_by = prev.get("referred_by")
    await state.clear()
    if referred_by:
        await state.update_data(referred_by=referred_by)
    await _ensure_user(message)
    if is_registered(message.from_user.id):
        db_user = get_user(message.from_user.id)
        name = (db_user or {}).get("display_name") or message.from_user.first_name
        await message.answer(
            get_already_registered(name),
            parse_mode="HTML",
            reply_markup=get_start_keyboard(message.from_user.id, registered=True),
        )
        return
    await message.answer(
        get_ask_name(),
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )
    await state.set_state(Registration.name)


@router.message(Registration.name)
async def reg_name(message: types.Message, state: FSMContext):
    name = (message.text or "").strip()
    if len(name) < 2 or len(name) > 60:
        await message.answer("Вкажи ім’я від 2 до 60 символів.")
        return
    await state.update_data(display_name=name)
    await message.answer(get_ask_phone(), parse_mode="HTML", reply_markup=get_phone_keyboard())
    await state.set_state(Registration.phone)


@router.message(Registration.phone, F.contact)
async def reg_phone_contact(message: types.Message, state: FSMContext):
    contact = message.contact
    # Only accept the user's own contact from the Telegram share button.
    if not contact or contact.user_id != message.from_user.id:
        await message.answer(
            "Номер приймається лише кнопкою «Поділитися номером» нижче "
            "(свій контакт із Telegram).",
            reply_markup=get_phone_keyboard(),
        )
        return
    await _save_phone_and_finish(message, state, contact.phone_number)


@router.message(Registration.phone)
async def reg_phone_text(message: types.Message, state: FSMContext):
    await message.answer(
        "Ручне введення номера вимкнено.\n"
        "Натисни кнопку «Поділитися номером» нижче 👇",
        reply_markup=get_phone_keyboard(),
    )


async def _save_phone_and_finish(message: types.Message, state: FSMContext, raw_phone: str):
    try:
        phone = poster.normalize_phone(raw_phone)
    except ValueError:
        await message.answer(
            "Некоректний номер телефону.\n"
            "Натисни «Поділитися номером» — підходять і українські, і міжнародні номери.",
            reply_markup=get_phone_keyboard(),
        )
        return
    await state.update_data(phone=phone)
    await _finish_registration(message, state)


async def _finish_registration(
    message: types.Message,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    if not data.get("display_name") or not data.get("phone"):
        await state.clear()
        await message.answer("Щось пішло не так. Почни знову: /start")
        return

    await state.clear()
    await _ensure_user(message)
    await message.answer("⏳ Створюємо картку в Крафт Кава…")

    try:
        client_id, card_number, bonus_given = await asyncio.to_thread(
            _create_loyalty_card,
            telegram_id=message.from_user.id,
            display_name=data["display_name"],
            phone=data["phone"],
            birthday=None,
        )
    except PosterClientBoundError as exc:
        log.warning(
            "Registration rebind blocked user=%s phone=%s poster=%s owner=%s",
            message.from_user.id,
            data["phone"],
            exc.poster_client_id,
            exc.owner_telegram_id,
        )
        await _notify_admins_rebinding(
            requester_id=message.from_user.id,
            requester_name=data.get("display_name") or message.from_user.first_name or "",
            phone=data["phone"],
            poster_client_id=exc.poster_client_id,
            owner_telegram_id=exc.owner_telegram_id,
        )
        await message.answer(
            _reg_error_text(exc),
            parse_mode="HTML",
            reply_markup=get_start_keyboard(message.from_user.id, registered=False),
        )
        return
    except Exception as exc:
        log.exception("Registration failed for %s", message.from_user.id)
        await message.answer(
            _reg_error_text(exc),
            parse_mode="HTML",
            reply_markup=get_start_keyboard(message.from_user.id, registered=False),
        )
        return

    save_registration(
        message.from_user.id,
        display_name=data["display_name"],
        phone=data["phone"],
        birthday=None,
        poster_client_id=client_id,
        card_number=card_number,
        welcome_bonus_given=bonus_given,
    )
    if bonus_given:
        touch_bonus_accrual(message.from_user.id)
    from database_functions.charge_db import init_loyalty_for_user
    from services.referrals import bind_referrer_on_registration
    from services.quests import build_quests_ui

    init_loyalty_for_user(message.from_user.id)
    referred_by = data.get("referred_by")
    db_after = get_user(message.from_user.id)
    if not referred_by and db_after and db_after.get("referred_by_user_id"):
        referred_by = int(db_after["referred_by_user_id"])
    if referred_by:
        bind_referrer_on_registration(message.from_user.id, int(referred_by))
    try:
        build_quests_ui(message.from_user.id)
    except Exception:
        log.exception("init quests for %s", message.from_user.id)

    bonus_text = get_welcome_bonus_uah() if bonus_given else 0
    await _send_registration_success(
        message,
        display_name=data["display_name"],
        bonus=bonus_text,
        card_number=card_number,
    )


async def _send_registration_success(
    message: types.Message,
    *,
    display_name: str,
    bonus: float,
    card_number: str,
) -> None:
    caption = get_registration_done(display_name, bonus, card_number)
    inline = get_open_card_inline()
    if not WEBAPP_URL:
        caption += (
            "\n\n<i>Мінізастосунок ще не підключено — покажи штрихкод на касі.</i>"
        )

    await set_chat_webapp_menu(bot, message.from_user.id, registered=True)

    pinned_id = None
    try:
        png = render_card_barcode_png(card_number)
        photo = BufferedInputFile(png.read(), filename="craft-card-barcode.png")
        # Photo without web_app — some clients fail to open Mini App from media captions.
        sent = await message.answer_photo(
            photo=photo,
            caption=caption,
            parse_mode="HTML",
        )
        pinned_id = sent.message_id
    except Exception as exc:
        log.warning("barcode photo failed: %s", exc)
        sent = await message.answer(caption, parse_mode="HTML")
        pinned_id = sent.message_id

    if pinned_id:
        try:
            await bot.pin_chat_message(
                chat_id=message.chat.id,
                message_id=pinned_id,
                disable_notification=True,
            )
        except TelegramBadRequest as exc:
            log.info("could not pin registration message: %s", exc)

    # Dedicated text + web_app button — most reliable open path right after signup.
    if inline:
        await message.answer(
            "Відкрий цифрову картку в мінізастосунку 👇",
            reply_markup=inline,
        )

    await message.answer(
        "Меню бота знизу — картка, Крафтики та підтримка.",
        reply_markup=get_start_keyboard(message.from_user.id, registered=True),
    )


def _create_loyalty_card(
    *,
    telegram_id: int,
    display_name: str,
    phone: str,
    birthday: str | None,
) -> tuple[int, str, bool]:
    """Return (poster_client_id, card_number, welcome_bonus_given).

    Sync Poster I/O — always call via asyncio.to_thread.
    card_number is an 8-digit code we generate and store in Poster as the
    bonus card number (same digits shown under the barcode in Mini App).
    """
    from database_functions.charge_db import allocate_card_number, is_valid_card_number

    existing = poster.find_client_by_phone(phone)

    if existing:
        client_id = int(existing["client_id"])
        linked = get_user_by_poster_client_id(client_id)
        if linked and int(linked["user_id"]) != int(telegram_id):
            raise PosterClientBoundError(
                poster_client_id=client_id,
                owner_telegram_id=int(linked["user_id"]),
                phone=phone,
            )

        current_card = (existing.get("card_number") or "").strip()
        if is_valid_card_number(current_card):
            card_number = current_card
        else:
            # Reject legacy test codes / EAN-13 — always 8 random digits.
            card_number = allocate_card_number()

        fields = {
            "client_name": display_name,
            "client_groups_id_client": poster.client_group_id(),
            "card_number": card_number,
        }
        if birthday:
            fields["birthday"] = birthday
        try:
            poster.update_client(client_id, **fields)
        except poster.PosterError:
            pass

        # Welcome once per phone / Poster client — never re-grant on empty balance.
        bonus_given = False
        if not welcome_already_given(phone=phone, poster_client_id=client_id):
            amount = get_welcome_bonus_uah()
            if amount > 0:
                from database_functions import bonus_ledger_db as ldb
                from services.bonus_ops import set_absolute_bonus

                result = set_absolute_bonus(
                    op_key=f"welcome:poster:{client_id}",
                    user_id=int(telegram_id),
                    poster_client_id=int(client_id),
                    target_uah=amount,
                    reason=ldb.REASON_WELCOME,
                    title=ldb.REASON_TITLES_UK[ldb.REASON_WELCOME],
                )
                bonus_given = result.get("status") == "ok"
        return client_id, card_number, bonus_given

    if welcome_already_given(phone=phone):
        card_number = allocate_card_number()
        client_id = poster.create_client(
            name=display_name,
            phone=phone,
            card_number=card_number,
            birthday=birthday,
            bonus_uah=0,
        )
        return client_id, card_number, False

    card_number = allocate_card_number()
    amount = get_welcome_bonus_uah()
    client_id = poster.create_client(
        name=display_name,
        phone=phone,
        card_number=card_number,
        birthday=birthday,
        bonus_uah=amount,
    )
    if amount > 0:
        from database_functions import bonus_ledger_db as ldb
        from database_functions.bonus_ledger_db import create_pending, mark_posted

        row = create_pending(
            op_key=f"welcome:poster:{client_id}",
            user_id=int(telegram_id),
            poster_client_id=int(client_id),
            amount_uah=amount,
            reason=ldb.REASON_WELCOME,
            title=ldb.REASON_TITLES_UK[ldb.REASON_WELCOME],
        )
        mark_posted(int(row["id"]), balance_after=amount)
        try:
            from database_functions.client_db import set_last_known_bonus

            set_last_known_bonus(int(telegram_id), amount)
        except Exception:
            pass
    return client_id, card_number, True


@router.message(F.text == "🪪 Моя картка")
async def open_card_fallback(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    user = get_user(message.from_user.id)
    inline = get_open_card_inline()
    if inline:
        await message.answer(
            "Відкрий картку кнопкою нижче — так Telegram передасть дані для входу 👇",
            reply_markup=inline,
        )
        return
    await message.answer(
        f"Код картки: <code>{user.get('card_number')}</code>\n"
        "Мінізастосунок з’явиться після налаштування WEBAPP_URL.",
        parse_mode="HTML",
    )


@router.message(F.text.in_(["☕ Про Крафт Кава", "☕ Про Craft Coffee"]))
async def about(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    await message.answer(
        get_about_text(),
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=get_about_keyboard(),
    )


@router.message(F.text == "🎯 Квести", ~IsAdmin())
async def quests_menu(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    from database_functions import quest_campaigns_db as qcdb
    from services.quests import build_quests_ui, quests_runtime_enabled

    camps = qcdb.list_active_campaigns()
    for c in camps:
        try:
            qcdb.log_campaign_event(int(c["id"]), int(message.from_user.id), "view")
        except Exception:
            pass

    if not camps and not quests_runtime_enabled():
        await message.answer(
            "🎯 <b>Квести</b>\n\n"
            "Зараз активних акцій немає — скоро зʼявляться сезонні квести.\n"
            "Слідкуй за розсилкою Крафт Кава.",
            parse_mode="HTML",
        )
        return

    ui = await asyncio.to_thread(build_quests_ui, message.from_user.id)
    lines = ["🎯 <b>Квести та акції</b>", ""]
    if camps:
        lines.append("<b>Зараз активні:</b>")
        for c in camps:
            end = c.get("ends_at")
            tail = f" · до {html.escape(str(end))}" if end else ""
            lines.append(f"• <b>{html.escape(c.get('title') or '')}</b>{tail}")
            if c.get("description"):
                lines.append(f"  <i>{html.escape(c['description'])}</i>")
        lines.append("")
    active = ui.get("active") or []
    done = ui.get("done") or []
    if active:
        lines.append("<b>Твій прогрес:</b>")
        for q in active[:8]:
            lines.append(
                f"• {html.escape(q.get('title') or q.get('key') or '')}: "
                f"<b>{q.get('progress', 0):g}/{q.get('target', 1):g}</b>"
                f" · +{float(q.get('reward_uah') or 0):g} К"
            )
    elif done:
        lines.append("Усі поточні квести виконано ✅")
    else:
        lines.append("Зроби покупку з карткою — прогрес зʼявиться тут.")
    if WEBAPP_URL:
        lines.append("")
        lines.append("Деталі також у мініапі (вкладка квестів).")
    kb = None
    if WEBAPP_URL:
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Відкрити в мініапі",
                        web_app=WebAppInfo(url=f"{WEBAPP_URL}/quests"),
                    )
                ]
            ]
        )
    await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("mb:"))
async def mailing_button_click(callback: types.CallbackQuery):
    """Track poll-button clicks from broadcasts: mb:{job_id}:{btn_key}."""
    from database_functions import mailing_jobs_db as mdb
    import json

    parts = (callback.data or "").split(":")
    if len(parts) < 3:
        await callback.answer()
        return
    try:
        job_id = int(parts[1])
        btn_key = parts[2]
    except ValueError:
        await callback.answer()
        return
    _ensure_user_from_tg(callback.from_user)
    label = btn_key
    try:
        job = mdb.get_job(job_id)
        if job:
            payload = json.loads(job.get("payload_json") or "{}")
            for row in payload.get("track_buttons") or []:
                for b in row:
                    if b.get("key") == btn_key:
                        label = b.get("label") or btn_key
                        break
    except Exception:
        pass
    first = mdb.record_button_click(
        job_id, btn_key, callback.from_user.id, btn_label=label
    )
    if first:
        await callback.answer(f"Вибір збережено: {label}", show_alert=False)
    else:
        await callback.answer("Вже враховано ✓")


@router.message(F.text.in_(["🎁 Гривні", "🎁 Бонуси", "🎁 Крафтики"]))
async def bonuses_info(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    user = get_user(message.from_user.id)
    lines = [get_faq_text()]
    if user and user.get("poster_client_id"):
        balance = None
        if user.get("last_known_bonus") is not None:
            try:
                balance = float(user["last_known_bonus"])
            except (TypeError, ValueError):
                balance = None
        if balance is None:
            try:
                balance = await asyncio.wait_for(
                    asyncio.to_thread(
                        poster.get_client_bonus_uah,
                        user["poster_client_id"],
                    ),
                    timeout=6.0,
                )
            except Exception:
                balance = None
        if balance is not None:
            lines.append(f"\n💳 <b>Твій баланс зараз:</b> {balance:g}")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(F.text.in_(["💬 Підтримка"]))
@router.message(Command("support"))
async def support(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    await message.answer(
        text=get_manager_text(),
        parse_mode="HTML",
        reply_markup=get_manager_keyboard(),
    )


async def _show_info(message: types.Message) -> None:
    opted_out = is_mailing_opted_out(message.from_user.id)
    await message.answer(
        get_info_text(opted_out=opted_out),
        parse_mode="HTML",
        reply_markup=get_info_keyboard(opted_out=opted_out),
    )


@router.message(F.text.in_(["ℹ️ Інфо", "🔔 Розсилка"]))
@router.message(Command("info", "mailing", "unsubscribe", "subscribe"))
async def info_menu(message: types.Message):
    await _ensure_user(message)
    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    cmd = (message.text or "").strip().lower()
    from database_functions.client_db import OPT_OUT_USER

    if cmd.startswith("/unsubscribe"):
        set_mailing_opt_out(message.from_user.id, True, reason=OPT_OUT_USER)
    elif cmd.startswith("/subscribe"):
        set_mailing_opt_out(message.from_user.id, False)
    await _show_info(message)


def _ensure_user_from_tg(user: types.User) -> None:
    if not check_user(user.id):
        add_user(
            user.id,
            user.username,
            user.first_name,
            user.last_name,
            user.language_code or "uk",
        )
    else:
        update_user_activity(user.id)


@router.callback_query(F.data == "mailing_opt_out")
async def mailing_opt_out_cb(callback: types.CallbackQuery):
    from database_functions.client_db import OPT_OUT_USER

    _ensure_user_from_tg(callback.from_user)
    set_mailing_opt_out(callback.from_user.id, True, reason=OPT_OUT_USER)
    await callback.answer("Відписано від розсилки", show_alert=True)
    try:
        await callback.message.edit_text(
            get_info_text(opted_out=True),
            parse_mode="HTML",
            reply_markup=get_info_keyboard(opted_out=True),
        )
    except Exception:
        try:
            await callback.message.answer(
                get_info_text(opted_out=True),
                parse_mode="HTML",
                reply_markup=get_info_keyboard(opted_out=True),
            )
        except Exception:
            pass


@router.callback_query(F.data == "mailing_opt_in")
async def mailing_opt_in_cb(callback: types.CallbackQuery):
    _ensure_user_from_tg(callback.from_user)
    set_mailing_opt_out(callback.from_user.id, False)
    await callback.answer("Підписку увімкнено", show_alert=True)
    try:
        await callback.message.edit_text(
            get_info_text(opted_out=False),
            parse_mode="HTML",
            reply_markup=get_info_keyboard(opted_out=False),
        )
    except Exception:
        await callback.message.answer(
            get_info_text(opted_out=False),
            parse_mode="HTML",
            reply_markup=get_info_keyboard(opted_out=False),
        )


@router.message(F.web_app_data)
async def webapp_data_outside_flow(message: types.Message):
    """WebApp sendData outside registration — avoid unhandled updates."""
    from database_functions.client_db import is_registered

    if not is_registered(message.from_user.id):
        await _prompt_need_card(message)
        return
    await message.answer(
        "Якщо картка не відкрилась — натисни «🪪 Моя картка» або /start",
        reply_markup=get_start_keyboard(message.from_user.id, registered=True),
    )


@router.message(StateFilter(None), ~F.text.startswith("/"), NotRegistered(), ~IsAdmin())
async def guest_without_card(message: types.Message):
    """Unregistered user messages outside registration (do not catch admin)."""
    if not message.from_user or not message.text:
        return
    await _ensure_user(message)
    await _prompt_need_card(message)


async def on_startup(router):
    import asyncio

    from config import POSTER_TOKEN
    from services.backup_cron import start_backup_cron
    from services.balance_sync import start_balance_sync
    from services.loyalty_cron import start_loyalty_cron

    me = await bot.get_me()
    create_dbs()
    # Fast path only: resolve group id. Full client migrate is background —
    # awaiting it on startup was blocking the bot for 10+ minutes.
    if POSTER_TOKEN:
        try:
            await asyncio.to_thread(poster.init_client_group)
        except Exception:
            log.exception("Poster client group resolve on startup")

        async def _bg_group_migrate() -> None:
            try:
                report = await asyncio.to_thread(
                    poster.migrate_registered_bot_clients_to_group
                )
                log.info("Poster group migrate (bg): %s", report)
            except Exception:
                log.exception("Poster client group migrate (bg)")

        asyncio.create_task(_bg_group_migrate(), name="poster_group_migrate")

    await set_webapp_menu(bot)
    start_loyalty_cron(bot)
    start_backup_cron(bot)
    start_balance_sync()
    try:
        from services.quest_cron import start_quest_cron

        start_quest_cron()
    except Exception:
        log.exception("quest cron start")
    try:
        from services.bonus_ops import resume_incomplete_ops

        await asyncio.to_thread(lambda: resume_incomplete_ops(limit=50))
    except Exception:
        log.exception("bonus ops resume on startup")
    try:
        from database_functions import mailing_jobs_db as mdb
        from handlers.admin_handlers.mailing_handlers import run_mailing_job

        for job in mdb.list_incomplete_jobs():
            asyncio.create_task(
                run_mailing_job(int(job["id"])),
                name=f"mailing_resume_{job['id']}",
            )
            log.info("resuming mailing job #%s", job["id"])
    except Exception:
        log.exception("mailing resume on startup")
    log.info("Bot @%s started", me.username)
    if WEBAPP_URL:
        log.info("Mini App: %s", WEBAPP_URL)
        log.info("Poster webhook: %s/webhook/poster", WEBAPP_URL)
    else:
        log.warning("WEBAPP_URL is empty — Mini App button and webhook URL disabled")

    from services import apple_wallet, google_wallet

    if apple_wallet.is_configured():
        log.info("Apple Wallet: ready")
    else:
        log.warning("Apple Wallet: not configured (certs / PASS_TYPE_ID)")
    if google_wallet.is_configured():
        try:
            import google.auth  # noqa: F401
        except ImportError:
            log.error(
                "Google Wallet: missing package — run: pip install -r requirements.txt "
                "(need google-auth)"
            )
        else:
            log.info("Google Wallet: ready (%s)", google_wallet.status().get("class_id"))
    else:
        log.warning(
            "Google Wallet: not configured — copy telebots-e-commerce-*.json to server "
            "and set GOOGLE_APPLICATION_CREDENTIALS in .env"
        )


async def on_shutdown(router):
    from services.backup_cron import stop_backup_cron
    from services.balance_sync import stop_balance_sync
    from services.loyalty_cron import stop_loyalty_cron

    await stop_loyalty_cron()
    await stop_backup_cron()
    await stop_balance_sync()
    me = await bot.get_me()
    log.info("Bot @%s stopped", me.username)
