"""Loyalty settings (welcome bonus, cashback %)."""
from __future__ import annotations

from config import (
    ACH_DAYS_15_REWARD_UAH,
    ACH_DAYS_30_REWARD_UAH,
    ACH_DAYS_5_REWARD_UAH,
    ANNUAL_BIRTHDAY_BONUS_UAH,
    BIRTHDAY_BONUS_UAH,
    CASHBACK_PERCENT,
    QUEST_COMBO_REWARD_UAH,
    QUEST_DRINKS_REWARD_UAH,
    QUEST_VISITS_REWARD_UAH,
    QUEST_WINDOW_DAYS,
    REFERRAL_BONUS_UAH,
    SUPPORT_USERNAME,
    WELCOME_BONUS_UAH,
)
from database_functions.db import get_connection

conn = get_connection()
cursor = conn.cursor()

DEFAULT_GIFT_MESSAGE = (
    "🎁 +{amount} Крафтиків від Крафт Кава.\n"
    "Дякуємо, що з нами ☕"
)


REWARD_SETTING_KEYS = (
    "welcome_bonus_uah",
    "birthday_bonus_uah",
    "annual_birthday_bonus_uah",
    "referral_bonus_uah",
    "quest_visits_reward_uah",
    "quest_combo_reward_uah",
    "quest_drinks_reward_uah",
    "ach_days_5_reward_uah",
    "ach_days_15_reward_uah",
    "ach_days_30_reward_uah",
)


def _defaults() -> dict[str, str]:
    return {
        "welcome_bonus_uah": str(WELCOME_BONUS_UAH),
        "cashback_percent": str(CASHBACK_PERCENT),
        "birthday_bonus_uah": str(BIRTHDAY_BONUS_UAH),
        "annual_birthday_bonus_uah": str(ANNUAL_BIRTHDAY_BONUS_UAH),
        "referral_bonus_uah": str(REFERRAL_BONUS_UAH),
        "quest_visits_reward_uah": str(QUEST_VISITS_REWARD_UAH),
        "quest_combo_reward_uah": str(QUEST_COMBO_REWARD_UAH),
        "quest_drinks_reward_uah": str(QUEST_DRINKS_REWARD_UAH),
        "ach_days_5_reward_uah": str(ACH_DAYS_5_REWARD_UAH),
        "ach_days_15_reward_uah": str(ACH_DAYS_15_REWARD_UAH),
        "ach_days_30_reward_uah": str(ACH_DAYS_30_REWARD_UAH),
        "quest_window_days": str(QUEST_WINDOW_DAYS),
        "support_username": SUPPORT_USERNAME,
        "gift_message": DEFAULT_GIFT_MESSAGE,
    }


def create_settings_table():
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_transactions (
            transaction_id TEXT PRIMARY KEY,
            poster_client_id INTEGER,
            telegram_user_id INTEGER,
            payed_sum_uah REAL,
            bonus_uah REAL,
            processed_at TEXT
        )
        """
    )
    conn.commit()
    _migrate_processed_transactions()
    for key, value in _defaults().items():
        cursor.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            (key, value),
        )
    # Starter cashback is 1% (tier system); migrate old default 5.
    row = cursor.execute(
        "SELECT value FROM settings WHERE key = 'cashback_percent'"
    ).fetchone()
    if row and str(row["value"]).strip() in ("5", "5.0"):
        cursor.execute(
            "UPDATE settings SET value = ? WHERE key = 'cashback_percent'",
            (str(CASHBACK_PERCENT),),
        )
    conn.commit()


def _migrate_processed_transactions() -> None:
    cols = {row[1] for row in cursor.execute("PRAGMA table_info(processed_transactions)").fetchall()}
    if "bonus_spent_uah" not in cols:
        cursor.execute(
            "ALTER TABLE processed_transactions ADD COLUMN bonus_spent_uah REAL DEFAULT 0"
        )
    extras = {
        "products_json": "TEXT",
        "spot_id": "INTEGER",
        "spot_name": "TEXT",
        "date_close": "TEXT",
    }
    for col, decl in extras.items():
        if col not in cols:
            cursor.execute(f"ALTER TABLE processed_transactions ADD COLUMN {col} {decl}")
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_pt_telegram_user "
        "ON processed_transactions(telegram_user_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_pt_user_spot "
        "ON processed_transactions(telegram_user_id, spot_name)"
    )
    conn.commit()


def get_setting(key: str, default: str | None = None) -> str:
    row = cursor.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row:
        return row["value"]
    if default is not None:
        return default
    return _defaults().get(key, "")


def set_setting(key: str, value: str) -> None:
    cursor.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()


def get_welcome_bonus_uah() -> float:
    try:
        return float(get_setting("welcome_bonus_uah", str(WELCOME_BONUS_UAH)))
    except ValueError:
        return float(WELCOME_BONUS_UAH)


def get_cashback_percent() -> float:
    try:
        return float(get_setting("cashback_percent", str(CASHBACK_PERCENT)))
    except ValueError:
        return float(CASHBACK_PERCENT)


def set_welcome_bonus_uah(amount: float) -> None:
    set_setting("welcome_bonus_uah", f"{float(amount):g}")


def set_cashback_percent(percent: float) -> None:
    set_setting("cashback_percent", f"{float(percent):g}")


def get_birthday_bonus_uah() -> float:
    try:
        return float(get_setting("birthday_bonus_uah", str(BIRTHDAY_BONUS_UAH)))
    except ValueError:
        return float(BIRTHDAY_BONUS_UAH)


def get_referral_bonus_uah() -> float:
    try:
        return float(get_setting("referral_bonus_uah", str(REFERRAL_BONUS_UAH)))
    except ValueError:
        return float(REFERRAL_BONUS_UAH)


def _float_setting(key: str, fallback: float) -> float:
    try:
        return float(get_setting(key, str(fallback)))
    except ValueError:
        return float(fallback)


def get_annual_birthday_bonus_uah() -> float:
    return _float_setting("annual_birthday_bonus_uah", ANNUAL_BIRTHDAY_BONUS_UAH)


def get_quest_visits_reward_uah() -> float:
    return _float_setting("quest_visits_reward_uah", QUEST_VISITS_REWARD_UAH)


def get_quest_combo_reward_uah() -> float:
    return _float_setting("quest_combo_reward_uah", QUEST_COMBO_REWARD_UAH)


def get_quest_drinks_reward_uah() -> float:
    return _float_setting("quest_drinks_reward_uah", QUEST_DRINKS_REWARD_UAH)


def get_ach_days_5_reward_uah() -> float:
    return _float_setting("ach_days_5_reward_uah", ACH_DAYS_5_REWARD_UAH)


def get_ach_days_15_reward_uah() -> float:
    return _float_setting("ach_days_15_reward_uah", ACH_DAYS_15_REWARD_UAH)


def get_ach_days_30_reward_uah() -> float:
    return _float_setting("ach_days_30_reward_uah", ACH_DAYS_30_REWARD_UAH)


def get_quest_window_days() -> int:
    try:
        return max(1, int(float(get_setting("quest_window_days", str(QUEST_WINDOW_DAYS)))))
    except ValueError:
        return int(QUEST_WINDOW_DAYS)


def normalize_support_username(raw: str) -> str:
    """Return bare Telegram username or raise ValueError."""
    u = (raw or "").strip()
    if u.startswith("https://t.me/"):
        u = u.split("t.me/", 1)[-1]
    elif u.startswith("t.me/"):
        u = u.split("t.me/", 1)[-1]
    u = u.split("?")[0].split("/")[0].strip().lstrip("@")
    if not u or len(u) < 5 or len(u) > 32:
        raise ValueError("username length")
    if not all(c.isalnum() or c == "_" for c in u):
        raise ValueError("username chars")
    return u


def get_gift_message() -> str:
    raw = (get_setting("gift_message", DEFAULT_GIFT_MESSAGE) or "").strip()
    return raw or DEFAULT_GIFT_MESSAGE


def set_gift_message(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        raise ValueError("empty")
    if len(clean) > 900:
        raise ValueError("too_long")
    set_setting("gift_message", clean)
    return clean


def render_gift_message(amount: float, name: str | None = None, template: str | None = None) -> str:
    import html

    src = (template if template is not None else get_gift_message()) or DEFAULT_GIFT_MESSAGE
    amount_s = f"{float(amount):g}"
    who = html.escape((name or "").strip()) or "друже"
    safe = html.escape(src)
    return safe.replace("{amount}", html.escape(amount_s)).replace("{name}", who)


def get_support_username() -> str:
    raw = get_setting("support_username", SUPPORT_USERNAME)
    try:
        return normalize_support_username(raw)
    except ValueError:
        return SUPPORT_USERNAME


def set_support_username(username: str) -> str:
    clean = normalize_support_username(username)
    set_setting("support_username", clean)
    return clean


def get_support_url() -> str:
    return f"https://t.me/{get_support_username()}"


def set_reward_uah(key: str, amount: float) -> None:
    if key not in REWARD_SETTING_KEYS and key != "cashback_percent":
        raise ValueError(f"unknown reward key: {key}")
    set_setting(key, f"{float(amount):g}")


def rewards_snapshot() -> dict:
    return {
        "welcome_bonus_uah": get_welcome_bonus_uah(),
        "birthday_bonus_uah": get_birthday_bonus_uah(),
        "annual_birthday_bonus_uah": get_annual_birthday_bonus_uah(),
        "referral_bonus_uah": get_referral_bonus_uah(),
        "quest_visits_reward_uah": get_quest_visits_reward_uah(),
        "quest_combo_reward_uah": get_quest_combo_reward_uah(),
        "quest_drinks_reward_uah": get_quest_drinks_reward_uah(),
        "ach_days_5_reward_uah": get_ach_days_5_reward_uah(),
        "ach_days_15_reward_uah": get_ach_days_15_reward_uah(),
        "ach_days_30_reward_uah": get_ach_days_30_reward_uah(),
        "quest_window_days": float(get_quest_window_days()),
        "cashback_percent": get_cashback_percent(),
        "support_username": get_support_username(),
    }


def is_transaction_processed(transaction_id: str | int) -> bool:
    row = cursor.execute(
        "SELECT 1 FROM processed_transactions WHERE transaction_id = ?",
        (str(transaction_id),),
    ).fetchone()
    return row is not None


def mark_transaction_processed(
    transaction_id: str | int,
    *,
    poster_client_id: int | None,
    telegram_user_id: int | None,
    payed_sum_uah: float,
    bonus_uah: float,
    bonus_spent_uah: float = 0,
    products_json: str | None = None,
    spot_id: int | None = None,
    spot_name: str | None = None,
    date_close: str | None = None,
) -> bool:
    """Atomically claim a receipt. Returns True only if this caller inserted the row."""
    from utils.kyiv_time import kyiv_now_str

    cursor.execute(
        """
        INSERT OR IGNORE INTO processed_transactions (
            transaction_id, poster_client_id, telegram_user_id,
            payed_sum_uah, bonus_uah, bonus_spent_uah, processed_at,
            products_json, spot_id, spot_name, date_close
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(transaction_id),
            poster_client_id,
            telegram_user_id,
            payed_sum_uah,
            bonus_uah,
            float(bonus_spent_uah or 0),
            kyiv_now_str(),
            products_json,
            spot_id,
            spot_name,
            date_close,
        ),
    )
    inserted = cursor.rowcount > 0
    conn.commit()
    return inserted


def mark_transaction_ignored(
    transaction_id: str | int,
    *,
    poster_client_id: int | None = None,
    payed_sum_uah: float = 0,
    bonus_spent_uah: float = 0,
) -> None:
    """Receipt seen; no bonuses (not a bot client, etc.)."""
    mark_transaction_processed(
        transaction_id,
        poster_client_id=poster_client_id,
        telegram_user_id=None,
        payed_sum_uah=payed_sum_uah,
        bonus_uah=0,
        bonus_spent_uah=bonus_spent_uah,
    )


def list_bonus_accruals_for_user(telegram_user_id: int, limit: int = 40) -> list[dict]:
    rows = cursor.execute(
        """
        SELECT transaction_id, payed_sum_uah, bonus_uah, bonus_spent_uah, processed_at,
               products_json, spot_id, spot_name, date_close
        FROM processed_transactions
        WHERE telegram_user_id = ? AND bonus_uah > 0
        ORDER BY processed_at DESC
        LIMIT ?
        """,
        (int(telegram_user_id), limit),
    ).fetchall()
    return [dict(r) for r in rows]


def list_purchases_for_user(telegram_user_id: int, limit: int = 40) -> list[dict]:
    """All closed receipts linked to this Telegram user (local loyalty log)."""
    rows = cursor.execute(
        """
        SELECT transaction_id, poster_client_id, payed_sum_uah, bonus_uah, bonus_spent_uah,
               processed_at, products_json, spot_id, spot_name, date_close
        FROM processed_transactions
        WHERE telegram_user_id = ?
        ORDER BY COALESCE(date_close, processed_at) DESC
        LIMIT ?
        """,
        (int(telegram_user_id), limit),
    ).fetchall()
    return [dict(r) for r in rows]


def update_purchase_details(
    transaction_id: str | int,
    *,
    products_json: str | None = None,
    spot_id: int | None = None,
    spot_name: str | None = None,
    date_close: str | None = None,
) -> None:
    """Backfill products/spot/date on an already processed receipt."""
    sets: list[str] = []
    vals: list = []
    if products_json is not None:
        sets.append("products_json = ?")
        vals.append(products_json)
    if spot_id is not None:
        sets.append("spot_id = ?")
        vals.append(spot_id)
    if spot_name is not None:
        sets.append("spot_name = ?")
        vals.append(spot_name)
    if date_close is not None:
        sets.append("date_close = ?")
        vals.append(date_close)
    if not sets:
        return
    vals.append(str(transaction_id))
    cursor.execute(
        f"UPDATE processed_transactions SET {', '.join(sets)} WHERE transaction_id = ?",
        vals,
    )
    conn.commit()
