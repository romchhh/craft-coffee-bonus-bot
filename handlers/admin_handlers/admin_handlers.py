import asyncio
import os
from datetime import datetime

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.types import FSInputFile

from database_functions.settings_db import (
    REWARD_SETTING_KEYS,
    get_cashback_percent,
    get_gift_message,
    get_support_username,
    rewards_snapshot,
    set_cashback_percent,
    set_gift_message,
    set_reward_uah,
    set_support_username,
    set_welcome_bonus_uah,
)
from keyboards.admin_keyboards import (
    admin_keyboard,
    get_export_database_keyboard,
    get_loyalty_settings_keyboard,
    get_referral_review_keyboard,
    get_stats_calendar_keyboard,
)
from keyboards.client_keyboards import get_start_keyboard
from main import bot
from states.admin_states import LoyaltySettings
from utils.admin_functions import format_statistics_message, generate_database_export
from utils.admin_menu import ADMIN_MENU_TEXTS
from utils.filters import IsAdmin


router = Router()

_REWARD_LABELS = {
    "welcome_bonus_uah": "Вітальний бонус",
    "birthday_bonus_uah": "Бонус за дату народження",
    "annual_birthday_bonus_uah": "Щорічний подарунок на ДН",
    "referral_bonus_uah": "Реферал (за друга)",
    "quest_visits_reward_uah": "Квест: 3 візити",
    "quest_combo_reward_uah": "Квест: напій + їжа",
    "quest_drinks_reward_uah": "Квест: 2 різні напої",
    "ach_days_5_reward_uah": "Досягнення: 5 днів",
    "ach_days_15_reward_uah": "Досягнення: 15 днів",
    "ach_days_30_reward_uah": "Досягнення: 30 днів",
}


def _esc_gift(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _loyalty_text() -> str:
    s = rewards_snapshot()
    return (
        "🎁 <b>Налаштування лояльності</b>\n\n"
        f"☕ Вітальний бонус: <b>{s['welcome_bonus_uah']:g}</b>\n"
        f"✉️ Текст подарунка:\n<code>{_esc_gift(get_gift_message())}</code>\n"
        f"🎂 За дату народження: <b>{s['birthday_bonus_uah']:g}</b>\n"
        f"🎁 Щорічно на ДН: <b>{s['annual_birthday_bonus_uah']:g}</b>\n"
        f"👥 Реферал: <b>{s['referral_bonus_uah']:g}</b>\n"
        f"📈 Кешбек (базовий / рівні): <b>{s['cashback_percent']:g}%</b>\n"
        "• 1 Крафтик = 1 грн знижки\n\n"
        "<b>Квести</b>\n"
        f"• 3 візити: <b>{s['quest_visits_reward_uah']:g}</b>\n"
        f"• Напій + їжа: <b>{s['quest_combo_reward_uah']:g}</b>\n"
        f"• 2 різні напої: <b>{s['quest_drinks_reward_uah']:g}</b>\n\n"
        "<b>Досягнення (дні)</b>\n"
        f"• 5 днів: <b>{s['ach_days_5_reward_uah']:g}</b>\n"
        f"• 15 днів: <b>{s['ach_days_15_reward_uah']:g}</b>\n"
        f"• 30 днів: <b>{s['ach_days_30_reward_uah']:g}</b>\n\n"
        f"Вікно квестів: <b>{int(s['quest_window_days'])} днів</b> від реєстрації.\n\n"
        "Кешбек і прогрес квестів — при закритті чека в Poster.\n"
        "Контакт підтримки клієнтів — у меню <b>💬 Контакт підтримки</b>."
    )


@router.message(IsAdmin(), F.text.in_(["👨‍💻 Адмін панель", "Адмін панель 💻", "/admin"]))
async def admin_panel(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Вітаю в адмін панелі. Ось ваші доступні опції.", reply_markup=admin_keyboard())


@router.message(IsAdmin(), F.text.in_(["Головне меню"]))
async def my_parcel(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    from database_functions.client_db import is_registered

    registered = is_registered(user_id)
    keyboard = get_start_keyboard(user_id, registered=registered)
    # Only switch reply keyboard — do not re-send registration welcome.
    await message.answer("Меню картки 👇", reply_markup=keyboard)


async def _stats_text(period_token: str = "all") -> str:
    return await asyncio.to_thread(format_statistics_message, period_token=period_token)


@router.message(IsAdmin(), F.text.in_(["Статистика"]))
async def statistic_handler(message: types.Message, state: FSMContext):
    await state.clear()
    await state.update_data(stats_period="all")
    # Local DB only — never blocks on live Poster N× API.
    response_message = await _stats_text("all")
    await message.answer(
        response_message,
        parse_mode="HTML",
        reply_markup=get_export_database_keyboard("all"),
    )


@router.callback_query(IsAdmin(), F.data == "st:noop")
async def stats_noop(callback: types.CallbackQuery):
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("st:p:"))
async def stats_period(callback: types.CallbackQuery, state: FSMContext):
    token = (callback.data or "").split(":", 2)[-1] or "all"
    await state.update_data(stats_period=token)
    text = await _stats_text(token)
    try:
        await callback.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=get_export_database_keyboard(token),
        )
    except Exception:
        await callback.message.answer(
            text,
            parse_mode="HTML",
            reply_markup=get_export_database_keyboard(token),
        )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.in_({"st:cal:day", "st:cal:rng"}))
async def stats_open_calendar(callback: types.CallbackQuery):
    from utils.stats_period import month_key, today_kyiv

    mode = "day" if (callback.data or "").endswith(":day") else "rng"
    await callback.message.edit_reply_markup(
        reply_markup=get_stats_calendar_keyboard(month=month_key(today_kyiv()), mode=mode)
    )
    await callback.answer("Обери дату" if mode == "day" else "Обери початок періоду")


@router.callback_query(IsAdmin(), F.data.startswith("st:m:"))
async def stats_calendar_month(callback: types.CallbackQuery):
    parts = (callback.data or "").split(":")
    month = parts[2] if len(parts) > 2 else ""
    mode = parts[3] if len(parts) > 3 else "day"
    range_start = parts[4] if len(parts) > 4 else None
    await callback.message.edit_reply_markup(
        reply_markup=get_stats_calendar_keyboard(month=month, mode=mode, range_start=range_start)
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("st:d:"))
async def stats_pick_day(callback: types.CallbackQuery, state: FSMContext):
    day = (callback.data or "").split(":")[-1]
    token = f"day:{day}"
    await state.update_data(stats_period=token)
    text = await _stats_text(token)
    try:
        await callback.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=get_export_database_keyboard(token),
        )
    except Exception:
        await callback.message.answer(text, parse_mode="HTML", reply_markup=get_export_database_keyboard(token))
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("st:s:"))
async def stats_pick_range_start(callback: types.CallbackQuery):
    from utils.stats_period import parse_ymd

    start = (callback.data or "").split(":")[-1]
    day = parse_ymd(start)
    month = day.strftime("%Y%m") if day else ""
    await callback.message.edit_reply_markup(
        reply_markup=get_stats_calendar_keyboard(month=month, mode="end", range_start=start)
    )
    await callback.answer("Тепер обери кінець періоду")


@router.callback_query(IsAdmin(), F.data.startswith("st:e:"))
async def stats_pick_range_end(callback: types.CallbackQuery, state: FSMContext):
    parts = (callback.data or "").split(":")
    start = parts[2] if len(parts) > 2 else ""
    end = parts[3] if len(parts) > 3 else start
    token = f"rng:{start}:{end}"
    await state.update_data(stats_period=token)
    text = await _stats_text(token)
    try:
        await callback.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=get_export_database_keyboard(token),
        )
    except Exception:
        await callback.message.answer(text, parse_mode="HTML", reply_markup=get_export_database_keyboard(token))
    await callback.answer()


@router.callback_query(IsAdmin(), F.data == "stats_refresh_poster")
async def stats_refresh_poster(callback: types.CallbackQuery, state: FSMContext):
    from services.balance_sync import run_full_sync

    await callback.answer("Запущено у фоні")
    chat_id = callback.message.chat.id

    async def _notify(text: str) -> None:
        await bot.send_message(chat_id, text, parse_mode="HTML")

    async def _job() -> None:
        report = await run_full_sync(notify=_notify)
        if report.get("status") != "ok":
            return
        try:
            data = await state.get_data()
            token = str(data.get("stats_period") or "all")
            text = await _stats_text(token)
            await bot.send_message(
                chat_id,
                text,
                parse_mode="HTML",
                reply_markup=get_export_database_keyboard(token),
            )
        except Exception as exc:
            await bot.send_message(chat_id, f"⚠️ Статистику після синку не зібрав: {exc}")

    asyncio.create_task(_job(), name="stats_balance_sync")


@router.message(IsAdmin(), F.text == "🎁 Лояльність")
async def loyalty_settings(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        _loyalty_text(),
        parse_mode="HTML",
        reply_markup=get_loyalty_settings_keyboard(),
    )


@router.callback_query(IsAdmin(), F.data == "loyalty_refresh")
async def loyalty_refresh(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        _loyalty_text(),
        parse_mode="HTML",
        reply_markup=get_loyalty_settings_keyboard(),
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("loyalty_edit:"))
async def loyalty_edit_reward(callback: types.CallbackQuery, state: FSMContext):
    key = (callback.data or "").split(":", 1)[-1]
    if key not in REWARD_SETTING_KEYS:
        await callback.answer("Невідоме поле", show_alert=True)
        return
    snap = rewards_snapshot()
    label = _REWARD_LABELS.get(key, key)
    await state.set_state(LoyaltySettings.edit_reward)
    await state.update_data(reward_key=key)
    await callback.message.answer(
        f"Введи нову суму бонусів для <b>{label}</b> "
        f"(зараз <b>{snap.get(key, 0):g}</b>).\n"
        "1 Крафтик = 1 грн знижки. Наприклад: <code>15</code>",
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data == "loyalty_edit_gift_text")
async def loyalty_edit_gift_text(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(LoyaltySettings.gift_message)
    current = get_gift_message()
    await callback.message.answer(
        "Надішли новий текст привітання, який клієнт отримає після подарунка Крафтиків.\n\n"
        f"Зараз:\n<code>{_esc_gift(current)}</code>\n\n"
        "Можна використати <code>{amount}</code> і <code>{name}</code>.\n"
        "Або напиши «Скасувати».",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(IsAdmin(), LoyaltySettings.gift_message, F.text, ~F.text.in_(ADMIN_MENU_TEXTS))
async def loyalty_save_gift_text(message: types.Message, state: FSMContext):
    raw = (message.text or "").strip()
    if raw.lower() in {"скасувати", "cancel", "/cancel"}:
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_keyboard())
        await message.answer(_loyalty_text(), parse_mode="HTML", reply_markup=get_loyalty_settings_keyboard())
        return
    try:
        saved = set_gift_message(raw)
    except ValueError:
        await message.answer("Текст порожній або довший за 900 символів.")
        return
    await state.clear()
    await message.answer(
        f"✅ Текст подарунка збережено:\n\n{_esc_gift(saved)}",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await message.answer(_loyalty_text(), parse_mode="HTML", reply_markup=get_loyalty_settings_keyboard())


@router.callback_query(IsAdmin(), F.data == "loyalty_edit_cashback")
async def loyalty_edit_cashback(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(LoyaltySettings.cashback_percent)
    await callback.message.answer(
        f"Введи відсоток кешбеку (зараз {get_cashback_percent():g}%).\n"
        "Наприклад: <code>5</code> або <code>7.5</code>",
        parse_mode="HTML",
    )
    await callback.answer()


def _support_settings_text() -> str:
    current = get_support_username()
    return (
        "💬 <b>Контакт підтримки</b>\n\n"
        f"Зараз клієнти пишуть сюди: <b>@{current}</b>\n"
        f"Посилання: https://t.me/{current}\n\n"
        "Цей контакт показується в боті в розділі «Підтримка»."
    )


@router.message(IsAdmin(), F.text == "💬 Контакт підтримки")
async def support_settings_menu(message: types.Message, state: FSMContext):
    from keyboards.admin_keyboards import get_support_confirm_keyboard

    await state.clear()
    await message.answer(
        _support_settings_text(),
        parse_mode="HTML",
        reply_markup=get_support_confirm_keyboard(),
        disable_web_page_preview=True,
    )


@router.callback_query(IsAdmin(), F.data == "loyalty_edit_support")
async def loyalty_edit_support(callback: types.CallbackQuery, state: FSMContext):
    current = get_support_username()
    await state.set_state(LoyaltySettings.support_username)
    await callback.message.answer(
        f"Введи Telegram-юзернейм підтримки (зараз <b>@{current}</b>).\n"
        "Можна з <code>@</code> або без, наприклад:\n"
        "<code>@Oleksandr_Hniezdilov</code>\n"
        "або <code>https://t.me/Oleksandr_Hniezdilov</code>",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(IsAdmin(), LoyaltySettings.support_username, F.text, ~F.text.in_(ADMIN_MENU_TEXTS))
async def loyalty_save_support(message: types.Message, state: FSMContext):
    from keyboards.admin_keyboards import get_support_confirm_keyboard

    raw = (message.text or "").strip()
    try:
        username = set_support_username(raw)
    except ValueError:
        await message.answer(
            "Некоректний юзернейм. Лише латиниця, цифри й `_`, довжина 5–32.\n"
            "Приклад: <code>Oleksandr_Hniezdilov</code>",
            parse_mode="HTML",
        )
        return
    await state.clear()
    await message.answer(
        f"✅ Контакт підтримки: <b>@{username}</b>\n"
        f"Клієнти писатимуть сюди: https://t.me/{username}",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
        disable_web_page_preview=True,
    )
    await message.answer(
        _support_settings_text(),
        parse_mode="HTML",
        reply_markup=get_support_confirm_keyboard(),
        disable_web_page_preview=True,
    )


@router.message(IsAdmin(), LoyaltySettings.edit_reward, F.text, ~F.text.in_(ADMIN_MENU_TEXTS))
async def loyalty_save_reward(message: types.Message, state: FSMContext):
    data = await state.get_data()
    key = data.get("reward_key")
    if key not in REWARD_SETTING_KEYS:
        await state.clear()
        await message.answer("Сесію скинуто. Відкрий «🎁 Лояльність» знову.")
        return
    raw = (message.text or "").replace(",", ".").strip()
    try:
        value = float(raw)
        if value < 0 or value > 10000:
            raise ValueError
    except ValueError:
        await message.answer("Введи число від 0 до 10000.")
        return
    if key == "welcome_bonus_uah":
        set_welcome_bonus_uah(value)
    else:
        set_reward_uah(key, value)
    label = _REWARD_LABELS.get(key, key)
    await state.clear()
    await message.answer(
        f"✅ {label}: <b>{value:g}</b>",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await message.answer(_loyalty_text(), parse_mode="HTML", reply_markup=get_loyalty_settings_keyboard())


@router.message(IsAdmin(), LoyaltySettings.cashback_percent, F.text, ~F.text.in_(ADMIN_MENU_TEXTS))
async def loyalty_save_cashback(message: types.Message, state: FSMContext):
    raw = (message.text or "").replace(",", ".").strip()
    try:
        value = float(raw)
        if value < 0 or value > 100:
            raise ValueError
    except ValueError:
        await message.answer(
            "Введи відсоток від 0 до 100.\n"
            "Або натисни пункт адмін-меню, щоб скасувати.",
        )
        return
    set_cashback_percent(value)
    await state.clear()
    await message.answer(
        f"✅ Кешбек збережено: <b>{value:g}%</b>",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await message.answer(_loyalty_text(), parse_mode="HTML", reply_markup=get_loyalty_settings_keyboard())


def _referral_review_text(items: list) -> str:
    if not items:
        return "👥 <b>Реферали на перевірці</b>\n\nЧерга порожня."
    from database_functions.anomalies_db import user_name_link
    from database_functions.client_db import get_user

    def _who(uid) -> str:
        try:
            iuid = int(uid)
        except (TypeError, ValueError):
            return f"<code>{uid}</code>"
        u = get_user(iuid) or {}
        name = u.get("display_name") or u.get("user_first_name") or iuid
        return f"{user_name_link(iuid, name, u.get('user_name'))} <code>{iuid}</code>"

    lines = [
        "👥 <b>Реферали на перевірці</b>",
        "З 6-го успішного запрошення за день — ручне підтвердження адміністратором.",
        "",
    ]
    for ref in items[:20]:
        lines.append(
            f"• #{ref.get('id')}: друг {_who(ref.get('friend_user_id'))} ← "
            f"{_who(ref.get('referrer_user_id'))} · "
            f"+{float(ref.get('amount_uah') or 0):g} · чек {ref.get('qualifying_tx_id') or '—'}"
        )
    return "\n".join(lines)


@router.message(IsAdmin(), F.text == "👥 Реферали")
async def referral_review_menu(message: types.Message, state: FSMContext):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    from database_functions.referrals_db import list_owner_review

    await state.clear()
    items = list_owner_review()
    kb = get_referral_review_keyboard(items)
    # prepend browse-all referrals
    rows = [
        [InlineKeyboardButton(text="📋 Хто кого привів", callback_data="clients_refs:0")],
        *kb.inline_keyboard,
    ]
    await message.answer(
        _referral_review_text(items)
        + "\n\nПовний список запрошень — «Хто кого привів».",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(IsAdmin(), F.data == "referral_review_list")
async def referral_review_list(callback: types.CallbackQuery):
    from database_functions.referrals_db import list_owner_review

    items = list_owner_review()
    await callback.message.edit_text(
        _referral_review_text(items),
        parse_mode="HTML",
        reply_markup=get_referral_review_keyboard(items),
    )
    await callback.answer()


@router.callback_query(IsAdmin(), F.data.startswith("referral_approve:"))
async def referral_approve(callback: types.CallbackQuery):
    from services.referrals import approve_owner_review
    from database_functions.referrals_db import list_owner_review

    try:
        rid = int((callback.data or "").split(":")[-1])
    except ValueError:
        await callback.answer("Невірний id", show_alert=True)
        return
    result = approve_owner_review(rid)
    if result.get("status") != "ok":
        await callback.answer("Вже оброблено або не знайдено", show_alert=True)
    else:
        await callback.answer(
            f"Ок · нарахування {result.get('available_at')}",
            show_alert=True,
        )
    items = list_owner_review()
    try:
        await callback.message.edit_text(
            _referral_review_text(items),
            parse_mode="HTML",
            reply_markup=get_referral_review_keyboard(items),
        )
    except Exception:
        pass


@router.callback_query(IsAdmin(), F.data == "export_database")
async def export_database(callback: types.CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "<b>ВИГРУЗКА БАЗИ ДАНИХ</b>\n\n"
        "Формую Excel у фоні — адмінка лишається живою…",
        parse_mode="HTML",
    )

    try:
        filename, users_count, links_count = await asyncio.to_thread(
            generate_database_export
        )
    except Exception as exc:
        await callback.message.answer(f"❌ Не вдалося сформувати Excel: {exc}")
        return

    try:
        file = FSInputFile(filename)
        await bot.send_document(
            callback.message.chat.id,
            document=file,
            caption=(
                f"📊 База даних експортована\n\n"
                f"👥 Користувачів: {users_count}\n"
                f"🔗 Посилань: {links_count}\n"
                f"📅 Дата: {datetime.now().strftime('%d.%m.%Y %H:%M')}"
            ),
        )
    finally:
        if os.path.exists(filename):
            try:
                os.remove(filename)
            except OSError:
                pass


@router.callback_query(IsAdmin(), F.data == "backup_db_now")
async def backup_db_now(callback: types.CallbackQuery):
    from services.backup_cron import send_backup_to_admins

    await callback.answer("Роблю бекап…")
    await callback.message.answer("💾 Створюю бекап SQLite і надсилаю адмінам у ЛС…")
    report = await send_backup_to_admins(bot, reason="ручний з адмін-панелі")
    if report.get("ok"):
        await callback.message.answer(
            f"✅ Бекап надіслано: {len(report.get('sent') or [])} адмін(ам).\n"
            f"Файл на сервері: <code>{report.get('path')}</code>",
            parse_mode="HTML",
        )
    else:
        err = "; ".join(report.get("errors") or ["невідома помилка"])
        await callback.message.answer(f"❌ Бекап не вдався: {err}")
