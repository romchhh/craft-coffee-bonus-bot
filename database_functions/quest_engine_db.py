"""Quest constructor persistence: defs, versions, progress, completions, audit."""
from __future__ import annotations

import json
import threading
from typing import Any

from database_functions.db import get_connection
from utils.kyiv_time import kyiv_now_str

_lock = threading.RLock()

STATUS_DRAFT = "draft"
STATUS_TESTING = "testing"
STATUS_PENDING = "pending_approval"
STATUS_SCHEDULED = "scheduled"
STATUS_ACTIVE = "active"
STATUS_PAUSED = "paused"
STATUS_LIMIT = "limit_exhausted"
STATUS_ENDED = "ended"
STATUS_ARCHIVED = "archived"

ALL_STATUSES = (
    STATUS_DRAFT,
    STATUS_TESTING,
    STATUS_PENDING,
    STATUS_SCHEDULED,
    STATUS_ACTIVE,
    STATUS_PAUSED,
    STATUS_LIMIT,
    STATUS_ENDED,
    STATUS_ARCHIVED,
)

CAT_QUEST = "quest"
CAT_PROMO = "promo"
CAT_PERSONAL = "personal"

# Statuses that still accept delayed receipts (7.1 / 12.1)
PROCESSABLE_STATUSES = frozenset(
    {
        STATUS_ACTIVE,
        STATUS_PAUSED,
        STATUS_LIMIT,
        STATUS_ENDED,
        STATUS_ARCHIVED,
        STATUS_TESTING,
    }
)


def _conn():
    return get_connection()


def _loads(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return {} if default is None else default
    try:
        return json.loads(raw)
    except Exception:
        return {} if default is None else default


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def create_quest_engine_tables() -> None:
    c = _conn()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS quest_defs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            public_id TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL DEFAULT 'quest',
            status TEXT NOT NULL DEFAULT 'draft',
            title TEXT NOT NULL DEFAULT '',
            author_user_id INTEGER,
            config_json TEXT NOT NULL DEFAULT '{}',
            version INTEGER NOT NULL DEFAULT 1,
            sort_priority INTEGER NOT NULL DEFAULT 100,
            budget_spent REAL NOT NULL DEFAULT 0,
            completions_total INTEGER NOT NULL DEFAULT 0,
            budget_alert_pct INTEGER NOT NULL DEFAULT 0,
            test_mode INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            published_at TEXT,
            paused_at TEXT,
            ended_at TEXT,
            archived_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_quest_defs_status ON quest_defs(status);
        CREATE INDEX IF NOT EXISTS idx_quest_defs_cat ON quest_defs(category, status);

        CREATE TABLE IF NOT EXISTS quest_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quest_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            config_json TEXT NOT NULL,
            effective_from TEXT NOT NULL,
            created_by INTEGER,
            reason TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(quest_id, version)
        );
        CREATE INDEX IF NOT EXISTS idx_quest_versions_q ON quest_versions(quest_id, effective_from);

        CREATE TABLE IF NOT EXISTS quest_participants (
            quest_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            activated_at TEXT,
            personal_ends_at TEXT,
            progress_json TEXT NOT NULL DEFAULT '{}',
            completions INTEGER NOT NULL DEFAULT 0,
            reward_sum REAL NOT NULL DEFAULT 0,
            last_receipt_at TEXT,
            ab_group TEXT,
            blocked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (quest_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS quest_receipts (
            transaction_id TEXT PRIMARY KEY,
            user_id INTEGER,
            poster_client_id INTEGER,
            closed_at TEXT,
            spot_id TEXT,
            payed_sum_uah REAL,
            payed_bonus_uah REAL,
            full_sum_uah REAL,
            discount_json TEXT,
            products_json TEXT,
            refunded INTEGER NOT NULL DEFAULT 0,
            refund_json TEXT,
            bound_by INTEGER,
            processed_at TEXT,
            raw_json TEXT
        );

        CREATE TABLE IF NOT EXISTS quest_contributions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quest_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            transaction_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(quest_id, user_id, transaction_id)
        );

        CREATE TABLE IF NOT EXISTS quest_completions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            op_key TEXT NOT NULL UNIQUE,
            quest_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            transaction_id TEXT,
            reward_uah REAL NOT NULL,
            period_key TEXT,
            status TEXT NOT NULL DEFAULT 'posted',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_quest_comp_q ON quest_completions(quest_id, user_id);

        CREATE TABLE IF NOT EXISTS quest_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quest_id INTEGER,
            actor_user_id INTEGER,
            action TEXT NOT NULL,
            reason TEXT,
            before_json TEXT,
            after_json TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quest_segments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            filters_json TEXT NOT NULL,
            created_by INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quest_views (
            quest_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            PRIMARY KEY (quest_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS quest_notify_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dedup_key TEXT NOT NULL UNIQUE,
            quest_id INTEGER,
            user_id INTEGER,
            ntype TEXT NOT NULL,
            channel TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quest_pauses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quest_id INTEGER NOT NULL,
            paused_at TEXT NOT NULL,
            resumed_at TEXT,
            extend_end INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS quest_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            config_json TEXT NOT NULL,
            builtin INTEGER NOT NULL DEFAULT 0,
            created_by INTEGER,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quest_refunds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            transaction_id TEXT NOT NULL,
            user_id INTEGER,
            kind TEXT NOT NULL,
            payload_json TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quest_suspicions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            quest_id INTEGER,
            transaction_id TEXT,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            reviewed INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS quest_audience_snap (
            quest_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            included_at TEXT NOT NULL,
            PRIMARY KEY (quest_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS quest_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    c.commit()
    _seed_templates()
    _seed_settings()


def _seed_settings() -> None:
    defaults = {
        "notify_daily_limit": "2",
        "notify_window_start": "09:00",
        "notify_window_end": "20:00",
        "finance_admin_ids": "[]",
        "module_enabled": "1",
    }
    c = _conn()
    for k, v in defaults.items():
        c.execute(
            "INSERT OR IGNORE INTO quest_settings(key, value) VALUES (?, ?)",
            (k, v),
        )
    c.commit()


def get_setting(key: str, default: str = "") -> str:
    row = _conn().execute(
        "SELECT value FROM quest_settings WHERE key = ?", (key,)
    ).fetchone()
    return str(row["value"]) if row else default


def set_setting(key: str, value: str) -> None:
    _conn().execute(
        "INSERT INTO quest_settings(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    _conn().commit()


def module_enabled() -> bool:
    return get_setting("module_enabled", "1") == "1"


BUILTIN_TEMPLATES = [
    (
        "Ранкова кава",
        {
            "title": "Ранкова кава",
            "emoji": "☕",
            "short_description": "Почни ранок із Kraft",
            "category": "quest",
            "participation_mode": "auto",
            "conditions": {
                "op": "and",
                "items": [
                    {
                        "type": "product_qty",
                        "qty": 1,
                        "product_ids": [],
                        "category_ids": [],
                        "count_mode": "any_receipts",
                    }
                ],
            },
            "reward": {"type": "fixed", "amount": 10},
            "repeat_mode": "daily",
            "schedule": {
                "all_day": False,
                "windows": [{"start": "08:00", "end": "10:00"}],
                "weekdays": [0, 1, 2, 3, 4],
            },
        },
    ),
    (
        "Мандрівник",
        {
            "title": "Мандрівник",
            "emoji": "🗺️",
            "short_description": "Завітай у кілька кавʼярень",
            "category": "quest",
            "conditions": {
                "op": "and",
                "items": [{"type": "unique_spots", "count": 3}],
            },
            "reward": {"type": "fixed", "amount": 50},
            "repeat_mode": "once",
        },
    ),
    (
        "Товарна акція",
        {
            "title": "Товарна акція",
            "emoji": "🎁",
            "short_description": "Купи товар — отримай Крафтики",
            "category": "promo",
            "conditions": {
                "op": "and",
                "items": [
                    {
                        "type": "product_qty",
                        "qty": 1,
                        "product_ids": [],
                        "count_mode": "same_receipt",
                    }
                ],
            },
            "reward": {"type": "fixed", "amount": 30},
            "repeat_mode": "unlimited",
            "unit_mode": "once_per_receipt",
        },
    ),
    (
        "Кава + десерт",
        {
            "title": "Кава + десерт",
            "emoji": "🥐",
            "short_description": "Комбо в одному чеку",
            "category": "quest",
            "conditions": {
                "op": "and",
                "items": [
                    {
                        "type": "combo",
                        "groups": [
                            {"product_ids": [], "category_ids": []},
                            {"product_ids": [], "category_ids": []},
                        ],
                    }
                ],
            },
            "reward": {"type": "fixed", "amount": 20},
            "repeat_mode": "once",
        },
    ),
    (
        "Повернення клієнта",
        {
            "title": "Повернення клієнта",
            "emoji": "💛",
            "short_description": "Повернись після перерви",
            "category": "personal",
            "conditions": {
                "op": "and",
                "items": [{"type": "receipt_count", "count": 1}],
            },
            "reward": {"type": "fixed", "amount": 25},
            "repeat_mode": "once",
            "audience": {
                "mode": "dynamic",
                "filters": {
                    "op": "and",
                    "items": [{"type": "last_purchase_before_days", "days": 30}],
                },
            },
        },
    ),
]


def _seed_templates() -> None:
    c = _conn()
    n = c.execute("SELECT COUNT(*) FROM quest_templates WHERE builtin = 1").fetchone()[0]
    if n:
        return
    now = kyiv_now_str()
    for name, cfg in BUILTIN_TEMPLATES:
        c.execute(
            """
            INSERT INTO quest_templates(name, config_json, builtin, created_at)
            VALUES (?, ?, 1, ?)
            """,
            (name, _dumps(cfg), now),
        )
    c.commit()


def _row_quest(row) -> dict | None:
    if not row:
        return None
    d = dict(row)
    d["config"] = _loads(d.get("config_json"))
    return d


def next_public_id() -> str:
    row = _conn().execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM quest_defs").fetchone()
    return f"Q{int(row['n']):05d}"


def insert_quest(
    *,
    public_id: str,
    category: str,
    title: str,
    author_user_id: int | None,
    config: dict,
    sort_priority: int = 100,
) -> dict:
    now = kyiv_now_str()
    with _lock:
        cur = _conn().execute(
            """
            INSERT INTO quest_defs(
                public_id, category, status, title, author_user_id, config_json,
                version, sort_priority, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                public_id,
                category,
                STATUS_DRAFT,
                title,
                author_user_id,
                _dumps(config),
                int(sort_priority),
                now,
                now,
            ),
        )
        qid = int(cur.lastrowid)
        _conn().execute(
            """
            INSERT INTO quest_versions(quest_id, version, config_json, effective_from, created_by, reason, created_at)
            VALUES (?, 1, ?, ?, ?, ?, ?)
            """,
            (qid, _dumps(config), now, author_user_id, "create", now),
        )
        _conn().commit()
    return get_quest(qid)  # type: ignore[return-value]


def get_quest(quest_id: int) -> dict | None:
    row = _conn().execute(
        "SELECT * FROM quest_defs WHERE id = ?", (int(quest_id),)
    ).fetchone()
    return _row_quest(row)


def get_quest_by_public_id(public_id: str) -> dict | None:
    row = _conn().execute(
        "SELECT * FROM quest_defs WHERE public_id = ?", (str(public_id),)
    ).fetchone()
    return _row_quest(row)


def list_quests(
    *,
    status: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> list[dict]:
    sql = "SELECT * FROM quest_defs WHERE 1=1"
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if category:
        sql += " AND category = ?"
        params.append(category)
    if q:
        sql += " AND (title LIKE ? OR public_id LIKE ?)"
        params.extend([f"%{q}%", f"%{q}%"])
    sql += " ORDER BY sort_priority ASC, id DESC"
    return [_row_quest(r) for r in _conn().execute(sql, params).fetchall()]  # type: ignore[misc]


def update_quest_row(quest_id: int, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = kyiv_now_str()
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [int(quest_id)]
    with _lock:
        _conn().execute(f"UPDATE quest_defs SET {cols} WHERE id = ?", vals)
        _conn().commit()


def save_config(quest_id: int, config: dict, *, bump_version: bool, actor: int | None, reason: str) -> dict:
    q = get_quest(quest_id)
    if not q:
        raise ValueError("quest_not_found")
    now = kyiv_now_str()
    version = int(q["version"] or 1)
    with _lock:
        if bump_version:
            version += 1
            _conn().execute(
                """
                INSERT INTO quest_versions(quest_id, version, config_json, effective_from, created_by, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(quest_id), version, _dumps(config), now, actor, reason, now),
            )
        else:
            _conn().execute(
                "UPDATE quest_versions SET config_json = ? WHERE quest_id = ? AND version = ?",
                (_dumps(config), int(quest_id), version),
            )
        _conn().execute(
            """
            UPDATE quest_defs
            SET config_json = ?, version = ?, title = ?, category = ?, sort_priority = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                _dumps(config),
                version,
                str(config.get("title") if config.get("title") is not None else q["title"]),
                str(config.get("category") or q["category"]),
                int(config.get("sort_priority") or q.get("sort_priority") or 100),
                now,
                int(quest_id),
            ),
        )
        _conn().commit()
    return get_quest(quest_id)  # type: ignore[return-value]


def version_at(quest_id: int, at_str: str) -> dict:
    """Config version effective at receipt close time (12.16)."""
    row = _conn().execute(
        """
        SELECT * FROM quest_versions
        WHERE quest_id = ? AND effective_from <= ?
        ORDER BY version DESC LIMIT 1
        """,
        (int(quest_id), at_str),
    ).fetchone()
    if not row:
        q = get_quest(quest_id)
        return {"version": int((q or {}).get("version") or 1), "config": (q or {}).get("config") or {}}
    return {"version": int(row["version"]), "config": _loads(row["config_json"])}


def write_audit(
    *,
    quest_id: int | None,
    actor_user_id: int | None,
    action: str,
    reason: str | None = None,
    before: Any = None,
    after: Any = None,
) -> None:
    _conn().execute(
        """
        INSERT INTO quest_audit(quest_id, actor_user_id, action, reason, before_json, after_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            quest_id,
            actor_user_id,
            action,
            reason,
            _dumps(before) if before is not None else None,
            _dumps(after) if after is not None else None,
            kyiv_now_str(),
        ),
    )
    _conn().commit()


def list_audit(quest_id: int, *, limit: int = 100) -> list[dict]:
    rows = _conn().execute(
        "SELECT * FROM quest_audit WHERE quest_id = ? ORDER BY id DESC LIMIT ?",
        (int(quest_id), int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def get_participant(quest_id: int, user_id: int) -> dict | None:
    row = _conn().execute(
        "SELECT * FROM quest_participants WHERE quest_id = ? AND user_id = ?",
        (int(quest_id), int(user_id)),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["progress"] = _loads(d.get("progress_json"))
    return d


def upsert_participant(quest_id: int, user_id: int, **fields: Any) -> dict:
    now = kyiv_now_str()
    existing = get_participant(quest_id, user_id)
    with _lock:
        if not existing:
            progress = fields.pop("progress", {})
            _conn().execute(
                """
                INSERT INTO quest_participants(
                    quest_id, user_id, activated_at, personal_ends_at, progress_json,
                    completions, reward_sum, last_receipt_at, ab_group, blocked, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(quest_id),
                    int(user_id),
                    fields.get("activated_at"),
                    fields.get("personal_ends_at"),
                    _dumps(progress),
                    int(fields.get("completions") or 0),
                    float(fields.get("reward_sum") or 0),
                    fields.get("last_receipt_at"),
                    fields.get("ab_group"),
                    int(fields.get("blocked") or 0),
                    now,
                    now,
                ),
            )
        else:
            progress = fields.pop("progress", existing.get("progress") or {})
            merged = {**existing, **fields, "progress": progress}
            _conn().execute(
                """
                UPDATE quest_participants SET
                    activated_at = ?, personal_ends_at = ?, progress_json = ?,
                    completions = ?, reward_sum = ?, last_receipt_at = ?,
                    ab_group = ?, blocked = ?, updated_at = ?
                WHERE quest_id = ? AND user_id = ?
                """,
                (
                    merged.get("activated_at"),
                    merged.get("personal_ends_at"),
                    _dumps(progress),
                    int(merged.get("completions") or 0),
                    float(merged.get("reward_sum") or 0),
                    merged.get("last_receipt_at"),
                    merged.get("ab_group"),
                    int(merged.get("blocked") or 0),
                    now,
                    int(quest_id),
                    int(user_id),
                ),
            )
        _conn().commit()
    return get_participant(quest_id, user_id)  # type: ignore[return-value]


def list_participants(quest_id: int) -> list[dict]:
    rows = _conn().execute(
        "SELECT * FROM quest_participants WHERE quest_id = ? ORDER BY updated_at DESC",
        (int(quest_id),),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["progress"] = _loads(d.get("progress_json"))
        out.append(d)
    return out


def save_receipt(payload: dict) -> bool:
    """Insert receipt snapshot. Returns False if already stored."""
    tid = str(payload["transaction_id"])
    with _lock:
        exists = _conn().execute(
            "SELECT 1 FROM quest_receipts WHERE transaction_id = ?", (tid,)
        ).fetchone()
        if exists:
            return False
        _conn().execute(
            """
            INSERT INTO quest_receipts(
                transaction_id, user_id, poster_client_id, closed_at, spot_id,
                payed_sum_uah, payed_bonus_uah, full_sum_uah, discount_json,
                products_json, refunded, refund_json, bound_by, processed_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tid,
                payload.get("user_id"),
                payload.get("poster_client_id"),
                payload.get("closed_at"),
                str(payload.get("spot_id") or "") or None,
                payload.get("payed_sum_uah"),
                payload.get("payed_bonus_uah"),
                payload.get("full_sum_uah"),
                _dumps(payload.get("discount") or {}),
                _dumps(payload.get("products") or []),
                int(payload.get("refunded") or 0),
                _dumps(payload.get("refund") or {}),
                payload.get("bound_by"),
                kyiv_now_str(),
                _dumps(payload.get("raw") or {}),
            ),
        )
        _conn().commit()
        return True


def get_receipt(transaction_id: str) -> dict | None:
    row = _conn().execute(
        "SELECT * FROM quest_receipts WHERE transaction_id = ?",
        (str(transaction_id),),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["products"] = _loads(d.get("products_json"), [])
    d["discount"] = _loads(d.get("discount_json"))
    d["refund"] = _loads(d.get("refund_json"))
    return d


def bind_receipt_user(transaction_id: str, user_id: int, bound_by: int | None) -> dict:
    rec = get_receipt(transaction_id)
    if not rec:
        raise ValueError("receipt_not_found")
    if rec.get("user_id") and int(rec["user_id"]) != int(user_id):
        raise ValueError("receipt_already_bound")
    with _lock:
        _conn().execute(
            "UPDATE quest_receipts SET user_id = ?, bound_by = ? WHERE transaction_id = ?",
            (int(user_id), bound_by, str(transaction_id)),
        )
        _conn().commit()
    return get_receipt(transaction_id)  # type: ignore[return-value]


def mark_receipt_refund(transaction_id: str, refund: dict) -> None:
    with _lock:
        _conn().execute(
            "UPDATE quest_receipts SET refunded = 1, refund_json = ? WHERE transaction_id = ?",
            (_dumps(refund), str(transaction_id)),
        )
        _conn().execute(
            """
            INSERT INTO quest_refunds(transaction_id, user_id, kind, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                str(transaction_id),
                refund.get("user_id"),
                str(refund.get("kind") or "full"),
                _dumps(refund),
                kyiv_now_str(),
            ),
        )
        _conn().commit()


def insert_contribution(
    *,
    quest_id: int,
    user_id: int,
    transaction_id: str,
    version: int,
    payload: dict,
) -> bool:
    try:
        with _lock:
            _conn().execute(
                """
                INSERT INTO quest_contributions(quest_id, user_id, transaction_id, version, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    int(quest_id),
                    int(user_id),
                    str(transaction_id),
                    int(version),
                    _dumps(payload),
                    kyiv_now_str(),
                ),
            )
            _conn().commit()
        return True
    except Exception:
        return False


def list_contributions(quest_id: int, user_id: int) -> list[dict]:
    rows = _conn().execute(
        """
        SELECT * FROM quest_contributions
        WHERE quest_id = ? AND user_id = ?
        ORDER BY id ASC
        """,
        (int(quest_id), int(user_id)),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["payload"] = _loads(d.get("payload_json"))
        out.append(d)
    return out


def completion_exists(op_key: str) -> bool:
    return (
        _conn().execute(
            "SELECT 1 FROM quest_completions WHERE op_key = ?", (op_key,)
        ).fetchone()
        is not None
    )


def insert_completion(
    *,
    op_key: str,
    quest_id: int,
    user_id: int,
    version: int,
    transaction_id: str | None,
    reward_uah: float,
    period_key: str | None,
) -> int | None:
    try:
        with _lock:
            cur = _conn().execute(
                """
                INSERT INTO quest_completions(
                    op_key, quest_id, user_id, version, transaction_id, reward_uah, period_key, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'posted', ?)
                """,
                (
                    op_key,
                    int(quest_id),
                    int(user_id),
                    int(version),
                    transaction_id,
                    float(reward_uah),
                    period_key,
                    kyiv_now_str(),
                ),
            )
            _conn().commit()
            return int(cur.lastrowid)
    except Exception:
        return None


def mark_completion_failed(op_key: str) -> None:
    with _lock:
        _conn().execute(
            "UPDATE quest_completions SET status = 'failed' WHERE op_key = ?",
            (op_key,),
        )
        _conn().commit()


def count_completions(
    quest_id: int,
    *,
    user_id: int | None = None,
    period_key: str | None = None,
) -> int:
    sql = "SELECT COUNT(*) FROM quest_completions WHERE quest_id = ? AND status = 'posted'"
    params: list[Any] = [int(quest_id)]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(int(user_id))
    if period_key is not None:
        sql += " AND period_key = ?"
        params.append(period_key)
    return int(_conn().execute(sql, params).fetchone()[0] or 0)


def sum_rewards(quest_id: int, user_id: int | None = None) -> float:
    sql = "SELECT COALESCE(SUM(reward_uah), 0) FROM quest_completions WHERE quest_id = ? AND status = 'posted'"
    params: list[Any] = [int(quest_id)]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(int(user_id))
    return float(_conn().execute(sql, params).fetchone()[0] or 0)


def list_completions(quest_id: int, user_id: int | None = None) -> list[dict]:
    if user_id is None:
        rows = _conn().execute(
            "SELECT * FROM quest_completions WHERE quest_id = ? ORDER BY id ASC",
            (int(quest_id),),
        ).fetchall()
    else:
        rows = _conn().execute(
            "SELECT * FROM quest_completions WHERE quest_id = ? AND user_id = ? ORDER BY id ASC",
            (int(quest_id), int(user_id)),
        ).fetchall()
    return [dict(r) for r in rows]


def add_budget_spent(quest_id: int, amount: float) -> dict:
    with _lock:
        _conn().execute(
            """
            UPDATE quest_defs
            SET budget_spent = budget_spent + ?, completions_total = completions_total + 1, updated_at = ?
            WHERE id = ?
            """,
            (float(amount), kyiv_now_str(), int(quest_id)),
        )
        _conn().commit()
    return get_quest(quest_id)  # type: ignore[return-value]


def log_view(quest_id: int, user_id: int) -> None:
    now = kyiv_now_str()
    _conn().execute(
        """
        INSERT INTO quest_views(quest_id, user_id, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(quest_id, user_id) DO UPDATE SET last_seen_at = excluded.last_seen_at
        """,
        (int(quest_id), int(user_id), now, now),
    )
    _conn().commit()


def count_views(quest_id: int) -> int:
    return int(
        _conn().execute(
            "SELECT COUNT(*) FROM quest_views WHERE quest_id = ?", (int(quest_id),)
        ).fetchone()[0]
        or 0
    )


def notify_seen(dedup_key: str) -> bool:
    return (
        _conn().execute(
            "SELECT 1 FROM quest_notify_log WHERE dedup_key = ?", (dedup_key,)
        ).fetchone()
        is not None
    )


def log_notify(
    *,
    dedup_key: str,
    quest_id: int | None,
    user_id: int | None,
    ntype: str,
    channel: str,
    status: str,
) -> bool:
    try:
        _conn().execute(
            """
            INSERT INTO quest_notify_log(dedup_key, quest_id, user_id, ntype, channel, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (dedup_key, quest_id, user_id, ntype, channel, status, kyiv_now_str()),
        )
        _conn().commit()
        return True
    except Exception:
        return False


def count_marketing_today(user_id: int, day: str) -> int:
    return int(
        _conn().execute(
            """
            SELECT COUNT(*) FROM quest_notify_log
            WHERE user_id = ? AND status = 'sent' AND substr(created_at, 1, 10) = ?
              AND ntype NOT IN ('reward', 'service')
            """,
            (int(user_id), day),
        ).fetchone()[0]
        or 0
    )


def start_pause(quest_id: int, *, extend_end: bool) -> None:
    _conn().execute(
        "INSERT INTO quest_pauses(quest_id, paused_at, extend_end) VALUES (?, ?, ?)",
        (int(quest_id), kyiv_now_str(), 1 if extend_end else 0),
    )
    _conn().commit()


def end_pause(quest_id: int) -> dict | None:
    row = _conn().execute(
        """
        SELECT * FROM quest_pauses
        WHERE quest_id = ? AND resumed_at IS NULL
        ORDER BY id DESC LIMIT 1
        """,
        (int(quest_id),),
    ).fetchone()
    if not row:
        return None
    _conn().execute(
        "UPDATE quest_pauses SET resumed_at = ? WHERE id = ?",
        (kyiv_now_str(), int(row["id"])),
    )
    _conn().commit()
    return dict(row)


def list_pauses(quest_id: int) -> list[dict]:
    rows = _conn().execute(
        "SELECT * FROM quest_pauses WHERE quest_id = ? ORDER BY id ASC",
        (int(quest_id),),
    ).fetchall()
    return [dict(r) for r in rows]


def in_pause_at(quest_id: int, at_str: str) -> bool:
    for p in list_pauses(quest_id):
        start = p.get("paused_at") or ""
        end = p.get("resumed_at") or "9999-12-31 23:59:59"
        if start <= at_str < end:
            return True
    return False


def snapshot_audience(quest_id: int, user_ids: list[int]) -> None:
    now = kyiv_now_str()
    with _lock:
        _conn().execute("DELETE FROM quest_audience_snap WHERE quest_id = ?", (int(quest_id),))
        for uid in user_ids:
            _conn().execute(
                "INSERT OR IGNORE INTO quest_audience_snap(quest_id, user_id, included_at) VALUES (?, ?, ?)",
                (int(quest_id), int(uid), now),
            )
        _conn().commit()


def in_audience_snap(quest_id: int, user_id: int) -> bool:
    return (
        _conn().execute(
            "SELECT 1 FROM quest_audience_snap WHERE quest_id = ? AND user_id = ?",
            (int(quest_id), int(user_id)),
        ).fetchone()
        is not None
    )


def list_audience_snap(quest_id: int) -> list[int]:
    rows = _conn().execute(
        "SELECT user_id FROM quest_audience_snap WHERE quest_id = ?",
        (int(quest_id),),
    ).fetchall()
    return [int(r["user_id"]) for r in rows]


def save_segment(name: str, filters: dict, created_by: int | None) -> int:
    now = kyiv_now_str()
    cur = _conn().execute(
        """
        INSERT INTO quest_segments(name, filters_json, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (name, _dumps(filters), created_by, now, now),
    )
    _conn().commit()
    return int(cur.lastrowid)


def list_segments() -> list[dict]:
    rows = _conn().execute("SELECT * FROM quest_segments ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["filters"] = _loads(d.get("filters_json"))
        out.append(d)
    return out


def list_templates() -> list[dict]:
    rows = _conn().execute("SELECT * FROM quest_templates ORDER BY builtin DESC, id ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["config"] = _loads(d.get("config_json"))
        out.append(d)
    return out


def save_template(name: str, config: dict, created_by: int | None) -> int:
    cur = _conn().execute(
        """
        INSERT INTO quest_templates(name, config_json, builtin, created_by, created_at)
        VALUES (?, ?, 0, ?, ?)
        """,
        (name, _dumps(config), created_by, kyiv_now_str()),
    )
    _conn().commit()
    return int(cur.lastrowid)


def add_suspicion(*, user_id: int | None, quest_id: int | None, transaction_id: str | None, reason: str) -> None:
    _conn().execute(
        """
        INSERT INTO quest_suspicions(user_id, quest_id, transaction_id, reason, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, quest_id, transaction_id, reason, kyiv_now_str()),
    )
    _conn().commit()


def list_suspicions(*, unreviewed_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM quest_suspicions"
    if unreviewed_only:
        sql += " WHERE reviewed = 0"
    sql += " ORDER BY id DESC LIMIT 200"
    return [dict(r) for r in _conn().execute(sql).fetchall()]


def delete_draft(quest_id: int) -> bool:
    q = get_quest(quest_id)
    if not q or q["status"] != STATUS_DRAFT:
        return False
    n = count_completions(quest_id)
    if n:
        return False
    with _lock:
        _conn().execute("DELETE FROM quest_defs WHERE id = ?", (int(quest_id),))
        _conn().execute("DELETE FROM quest_versions WHERE quest_id = ?", (int(quest_id),))
        _conn().commit()
    return True
