"""Quest constructor roles: admins prepare, owners publish (TZ 9.11 / T25–T26)."""
from __future__ import annotations

from database_functions.admin_db import get_all_admin_ids


def _parse_ids(raw: str) -> set[int]:
    out: set[int] = set()
    text = (raw or "").strip()
    if not text:
        return out
    inner = text[1:-1] if text.startswith("[") and text.endswith("]") else text
    for part in inner.split(","):
        part = part.strip()
        if part.isdigit() or (part.startswith("-") and part[1:].isdigit()):
            out.add(int(part))
    return out


def owner_ids() -> set[int]:
    """Oleksandr / Roksolana Telegram IDs from QUEST_OWNER_IDS."""
    from config import QUEST_OWNER_IDS

    ids = set(QUEST_OWNER_IDS or [])
    if ids:
        return ids
    # Fallback: usernames mapped via users table
    try:
        from config import QUEST_OWNER_USERNAMES
        from database_functions.client_db import get_user_id_by_username

        for name in QUEST_OWNER_USERNAMES or []:
            uid = get_user_id_by_username(name)
            if uid:
                ids.add(int(uid))
    except Exception:
        pass
    return ids


def is_admin(user_id: int) -> bool:
    try:
        return int(user_id) in set(get_all_admin_ids() or [])
    except Exception:
        return False


def is_owner(user_id: int) -> bool:
    uid = int(user_id)
    owners = owner_ids()
    if owners:
        return uid in owners
    # Unconfigured owners: deny publish (safer than treating every admin as owner)
    return False


def can_edit_drafts(user_id: int) -> bool:
    return is_admin(user_id) or is_owner(user_id)


def can_publish(user_id: int) -> bool:
    return is_owner(user_id)


def can_manage_active(user_id: int) -> bool:
    return is_owner(user_id)


def can_finance(user_id: int) -> bool:
    if is_owner(user_id):
        return True
    from database_functions.quest_engine_db import get_setting
    import json

    raw = get_setting("finance_admin_ids", "[]")
    try:
        ids = {int(x) for x in json.loads(raw)}
    except Exception:
        ids = set()
    return int(user_id) in ids
