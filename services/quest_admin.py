"""Quest constructor admin operations, validation, lifecycle."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from database_functions import quest_engine_db as qdb
from services.quest_audience import preview_audience
from services.quest_conditions import FORBIDDEN_MECHANICS, MECHANICS, assign_leaf_ids, walk_leaves
from services.quest_roles import can_edit_drafts, can_manage_active, can_publish
from services.quest_schedule import parse_bound
from utils.kyiv_time import kyiv_now_str, now_kyiv


INFO_FIELDS = {"title", "short_description", "emoji", "image_path", "rules_text", "rules_manual", "internal_note", "sort_priority"}
OWNER_LIVE_FIELDS = INFO_FIELDS | {"reward", "budget_uah", "global_completions_limit", "schedule", "audience", "notifications"}


def default_config() -> dict:
    return {
        "title": "",
        "short_description": "",
        "rules_text": "",
        "rules_manual": False,
        "emoji": "☕",
        "image_path": "",
        "internal_note": "",
        "category": "quest",
        "participation_mode": "auto",
        "sort_priority": 100,
        "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 1, "product_ids": [], "category_ids": [], "id": "c0"}]},
        "reward": {"type": "fixed", "amount": 10, "percent": 5, "percent_scope": "matching", "sum_mode": "cash"},
        "sum_mode": "cash",
        "unit_mode": "once_per_receipt",
        "repeat_mode": "once",
        "repeat_cap": 1,
        "carry_progress": True,
        "period_progress_carry": True,
        "budget_uah": None,
        "global_completions_limit": None,
        "per_user_reward_cap": None,
        "period_limits": {},
        "schedule": {
            "starts_at": None,
            "ends_at": None,
            "all_day": True,
            "weekdays": [0, 1, 2, 3, 4, 5, 6],
            "windows": [],
            "day_hours": {},
            "show_before_start": True,
            "personal_days": None,
        },
        "audience": {
            "mode": "dynamic",
            "include_new_after_start": True,
            "exclude_staff": True,
            "allow_staff": False,
            "exclude_user_ids": [],
            "filters": {"op": "and", "items": [{"type": "all"}]},
        },
        "compatibility": {"incompatible_quest_ids": []},
        "antifraud": {"min_gap_minutes": None, "max_receipts_per_day": None},
        "discounts": {"allow_promo_items": True, "allowed_types": None},
        "notifications": {
            "launch": True,
            "personal": True,
            "one_step": True,
            "completed": True,
            "ending_soon": True,
            "streak_risk": True,
            "ending_soon_hours": 24,
            "texts": {
                "launch": "{name}, новий квест «{title}» уже в Mini App.",
                "personal": "{name}, для тебе персональна пропозиція «{title}».",
                "one_step": "{name}, до «{title}» лишився один крок. Винагорода: {reward}.",
                "completed": "{name}, «{title}» виконано. +{reward} Крафтиків уже на балансі.",
                "ending_soon": "{name}, «{title}» завершується {ends_at}.",
                "streak_risk": "{name}, сьогодні варто зайти — інакше серія в «{title}» обірветься.",
            },
        },
        "ab_test": {"enabled": False, "control_percent": 50},
    }


def merge_config(base: dict | None, patch: dict | None) -> dict:
    cfg = default_config()
    if base:
        _deep_update(cfg, base)
    if patch:
        _deep_update(cfg, patch)
    cfg["conditions"] = assign_leaf_ids(cfg.get("conditions") or {})
    if not cfg.get("rules_manual"):
        cfg["rules_text"] = generate_rules(cfg)
    return cfg


def _deep_update(dst: dict, src: dict) -> None:
    for k, v in (src or {}).items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_update(dst[k], v)
        else:
            dst[k] = deepcopy(v)


def _leaf_rule(lf: dict) -> str:
    typ = lf.get("type")
    n = lf.get("qty") or lf.get("count") or lf.get("amount") or lf.get("days") or 1
    same = str(lf.get("count_mode") or "") == "same_receipt"
    try:
        from services.quest_catalog import leaf_names

        names = leaf_names(lf)
    except Exception:
        names = []
    goods = ", ".join(names[:6])
    extra = f" ({goods})" if goods else ""
    mapping = {
        "product_qty": f"Купи {n} од." + (f" {goods}" if goods else " обраних товарів") + (" в одному чеку" if same else ""),
        "receipt_count": f"Зроби {n} окремих покупок" + extra,
        "min_receipt_sum": f"Чек від {n} грн" + extra,
        "spend_sum": f"Витрать {n} грн" + extra,
        "combo": "Купи комбінацію товарів в одному чеку" + extra,
        "unique_spots": f"Зроби покупки у {n} різних кавʼярнях" + extra,
        "specific_spots": "Купуй у зазначених кавʼярнях" + extra,
        "streak_days": f"Купуй {n} днів поспіль" + extra,
        "repeat_same_day": f"Зроби {n} покупки в один день" + extra,
        "referrals": f"Запроси {n} друзів",
        "unique_products": f"Спробуй {n} різних товарів" + extra,
        "drink_size": f"Купи {n} напоїв обраного розміру" + extra + (" в одному чеку" if same else ""),
    }
    return mapping.get(typ, str(typ))


def generate_rules(cfg: dict) -> str:
    tree = cfg.get("conditions") or {}
    leaves = walk_leaves(tree)
    op = " або " if str(tree.get("op") or "and") == "or" else "; "
    bits = [_leaf_rule(lf) for lf in leaves]
    reward = cfg.get("reward") or {}
    if reward.get("type") == "percent":
        rew = f"{reward.get('percent')}% Крафтиків"
    else:
        rew = f"{reward.get('amount')} Крафтиків"
    sched = cfg.get("schedule") or {}
    hours = "цілодобово" if sched.get("all_day", True) else "у зазначені години"
    days = sched.get("weekdays") or [0, 1, 2, 3, 4, 5, 6]
    day_note = "" if len(days) == 7 else " у вибрані дні тижня"
    start = sched.get("starts_at") or "одразу після запуску"
    end = sched.get("ends_at") or "безстроково"
    mode = "Участь автоматична." if cfg.get("participation_mode") != "manual" else "Спочатку активуй квест у Mini App."
    personal = f" Персональний термін: {sched.get('personal_days')} дн." if sched.get("personal_days") else ""
    return (
        f"{cfg.get('title') or 'Квест'}. "
        + (op.join(bits) if bits else "Умови задає адміністратор")
        + f". Винагорода: {rew}. Період: {start} — {end}. Діє {hours}{day_note}.{personal} {mode}"
    )


def validate_config(cfg: dict) -> list[str]:
    errors = []
    if not str(cfg.get("title") or "").strip():
        errors.append("Потрібна назва")
    if not str(cfg.get("short_description") or "").strip():
        errors.append("Потрібен короткий опис")
    leaves = walk_leaves(cfg.get("conditions") or {})
    if not leaves:
        errors.append("Потрібна хоча б одна умова")
    for lf in leaves:
        typ = lf.get("type")
        if typ in FORBIDDEN_MECHANICS:
            errors.append("Механіка різних днів відвідування заборонена ТЗ")
        if typ not in MECHANICS:
            errors.append(f"Невідома механіка: {typ}")
        if typ == "combo":
            groups = lf.get("groups") or []
            filled = [g for g in groups if (g.get("product_ids") or g.get("category_ids"))]
            if len(filled) < 2:
                errors.append("Для комбо обери щонайменше дві групи товарів")
        if typ == "specific_spots" and not (lf.get("spot_ids") or []):
            errors.append("Для конкретних локацій обери хоча б одну кавʼярню")
        if typ in {"min_receipt_sum", "spend_sum"} and float(lf.get("amount") or 0) <= 0:
            errors.append("Грошова умова має бути більшою за 0")
        if typ in {"product_qty", "drink_size"} and not (
            lf.get("product_ids") or lf.get("category_ids") or lf.get("mod_ids")
        ):
            errors.append("Обери конкретні товари з меню Poster")
        if typ == "drink_size" and not (lf.get("mod_ids") or []):
            errors.append("Для розміру напою обери модифікацію з Poster")
    reward = cfg.get("reward") or {}
    if reward.get("type") == "percent":
        if float(reward.get("percent") or 0) <= 0:
            errors.append("Відсоток винагороди має бути > 0")
    else:
        if float(reward.get("amount") or 0) <= 0:
            errors.append("Винагорода має бути > 0")
    if cfg.get("rules_manual") and cfg.get("rules_text"):
        if "Крафтик" not in str(cfg.get("rules_text")) and "крафтик" not in str(cfg.get("rules_text")).lower():
            errors.append("Текст правил розходиться з умовами — виправ перед публікацією")
    sched = cfg.get("schedule") or {}
    start = parse_bound(sched.get("starts_at"))
    end = parse_bound(sched.get("ends_at"))
    if start and end and end <= start:
        errors.append("Дата завершення має бути пізніше старту")
    return errors


def max_possible_payout(cfg: dict, audience_size: int) -> dict:
    reward = cfg.get("reward") or {}
    amount = float(reward.get("amount") or 0) if reward.get("type") != "percent" else None
    budget = cfg.get("budget_uah")
    cap = cfg.get("global_completions_limit")
    unlimited = amount is None or (budget is None and cap is None and cfg.get("repeat_mode") == "unlimited")
    estimate = None
    if amount is not None:
        per_user = amount
        if cfg.get("repeat_mode") == "once":
            estimate = per_user * max(audience_size, 0)
        elif cap:
            estimate = per_user * int(cap)
        elif budget:
            estimate = float(budget)
    return {
        "unlimited_or_unknown": bool(unlimited and budget is None),
        "estimate_uah": estimate,
        "budget_uah": budget,
        "audience_size": audience_size,
    }


def create_quest(actor_id: int, config: dict | None = None) -> dict:
    if not can_edit_drafts(actor_id):
        raise PermissionError("admin_required")
    cfg = merge_config(None, config or {})
    q = qdb.insert_quest(
        public_id=qdb.next_public_id(),
        category=str(cfg.get("category") or "quest"),
        title=str(cfg.get("title") or "Новий квест"),
        author_user_id=actor_id,
        config=cfg,
        sort_priority=int(cfg.get("sort_priority") or 100),
    )
    qdb.write_audit(quest_id=int(q["id"]), actor_user_id=actor_id, action="create", after=cfg)
    return q


def save_draft(actor_id: int, quest_id: int, patch: dict) -> dict:
    if not can_edit_drafts(actor_id):
        raise PermissionError("admin_required")
    q = qdb.get_quest(quest_id)
    if not q:
        raise ValueError("not_found")
    status = q["status"]
    cfg = merge_config(q.get("config") or {}, patch)
    if status in {qdb.STATUS_ACTIVE, qdb.STATUS_PAUSED, qdb.STATUS_SCHEDULED, qdb.STATUS_LIMIT}:
        live = dict(q.get("config") or {})
        allowed = INFO_FIELDS | (OWNER_LIVE_FIELDS if can_manage_active(actor_id) else set())
        for k, v in (patch or {}).items():
            if k in allowed:
                if k in {"schedule", "audience", "notifications", "reward"} and isinstance(v, dict):
                    live.setdefault(k, {}).update(v)
                else:
                    live[k] = v
        cfg = merge_config(live, {})
        bump = "reward" in (patch or {}) or "schedule" in (patch or {})
        saved = qdb.save_config(quest_id, cfg, bump_version=bump, actor=actor_id, reason="live_edit")
    else:
        saved = qdb.save_config(quest_id, cfg, bump_version=False, actor=actor_id, reason="draft_save")
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="save", after=cfg)
    return saved


def duplicate_quest(actor_id: int, quest_id: int) -> dict:
    q = qdb.get_quest(quest_id)
    if not q:
        raise ValueError("not_found")
    cfg = merge_config(q.get("config") or {}, {"title": f"{q.get('title')} (копія)"})
    return create_quest(actor_id, cfg)


def submit_for_approval(actor_id: int, quest_id: int) -> dict:
    q = qdb.get_quest(quest_id)
    if not q:
        raise ValueError("not_found")
    errors = validate_config(q.get("config") or {})
    if errors:
        return {"status": "error", "errors": errors}
    qdb.update_quest_row(quest_id, status=qdb.STATUS_PENDING)
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="submit_approval")
    return {"status": "ok", "quest": qdb.get_quest(quest_id)}


def start_testing(actor_id: int, quest_id: int) -> dict:
    q = qdb.get_quest(quest_id)
    if not q:
        raise ValueError("not_found")
    qdb.update_quest_row(quest_id, status=qdb.STATUS_TESTING, test_mode=1)
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="testing")
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def publish_quest(actor_id: int, quest_id: int, *, start_now: bool = True) -> dict:
    if not can_publish(actor_id):
        raise PermissionError("owner_required")
    q = qdb.get_quest(quest_id)
    if not q:
        raise ValueError("not_found")
    cfg = q.get("config") or {}
    errors = validate_config(cfg)
    if errors:
        return {"status": "error", "errors": errors}
    now = now_kyiv()
    starts = parse_bound((cfg.get("schedule") or {}).get("starts_at"))
    status = qdb.STATUS_ACTIVE
    if starts and starts > now:
        status = qdb.STATUS_SCHEDULED
    qdb.update_quest_row(
        quest_id,
        status=status,
        published_at=kyiv_now_str(),
        test_mode=0,
    )
    qdb.save_config(quest_id, cfg, bump_version=True, actor=actor_id, reason="publish")
    aud = cfg.get("audience") or {}
    preview = preview_audience(aud)
    if str(aud.get("mode") or "") == "snapshot":
        qdb.snapshot_audience(quest_id, [int(x["user_id"]) for x in preview])
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="publish", after={"status": status})
    return {"status": "ok", "quest": qdb.get_quest(quest_id), "audience_size": len(preview)}


def pause_quest(actor_id: int, quest_id: int, *, extend_end: bool) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    qdb.start_pause(quest_id, extend_end=extend_end)
    qdb.update_quest_row(quest_id, status=qdb.STATUS_PAUSED, paused_at=kyiv_now_str())
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="pause", after={"extend_end": extend_end})
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def resume_quest(actor_id: int, quest_id: int) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    pause = qdb.end_pause(quest_id)
    q = qdb.get_quest(quest_id)
    cfg = (q or {}).get("config") or {}
    if pause and int(pause.get("extend_end") or 0) and (cfg.get("schedule") or {}).get("ends_at"):
        from services.quest_schedule import as_kyiv

        paused_at = as_kyiv(pause.get("paused_at"))
        resumed = now_kyiv()
        end = as_kyiv(cfg["schedule"]["ends_at"])
        if paused_at and end:
            cfg["schedule"]["ends_at"] = (end + (resumed - paused_at)).strftime("%Y-%m-%d %H:%M:%S")
            qdb.save_config(quest_id, cfg, bump_version=True, actor=actor_id, reason="pause_extend")
    qdb.update_quest_row(quest_id, status=qdb.STATUS_ACTIVE, paused_at=None)
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="resume")
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def end_quest(actor_id: int, quest_id: int) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    qdb.update_quest_row(quest_id, status=qdb.STATUS_ENDED, ended_at=kyiv_now_str())
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="end")
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def archive_quest(actor_id: int, quest_id: int) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    qdb.update_quest_row(quest_id, status=qdb.STATUS_ARCHIVED, archived_at=kyiv_now_str())
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="archive")
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def extend_quest(actor_id: int, quest_id: int, ends_at: str) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    q = qdb.get_quest(quest_id)
    cfg = merge_config((q or {}).get("config") or {}, {"schedule": {"ends_at": ends_at}})
    qdb.save_config(quest_id, cfg, bump_version=True, actor=actor_id, reason="extend")
    if q and q["status"] in {qdb.STATUS_ENDED, qdb.STATUS_LIMIT}:
        qdb.update_quest_row(quest_id, status=qdb.STATUS_ACTIVE, ended_at=None)
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="extend", after={"ends_at": ends_at})
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def increase_budget(actor_id: int, quest_id: int, budget_uah: float) -> dict:
    if not can_manage_active(actor_id):
        raise PermissionError("owner_required")
    q = qdb.get_quest(quest_id)
    cfg = merge_config((q or {}).get("config") or {}, {"budget_uah": float(budget_uah)})
    qdb.save_config(quest_id, cfg, bump_version=True, actor=actor_id, reason="budget")
    if q and q["status"] == qdb.STATUS_LIMIT:
        qdb.update_quest_row(quest_id, status=qdb.STATUS_ACTIVE, budget_alert_pct=0)
    qdb.write_audit(quest_id=quest_id, actor_user_id=actor_id, action="budget", after={"budget_uah": budget_uah})
    return qdb.get_quest(quest_id)  # type: ignore[return-value]


def tick_lifecycle() -> dict:
    """Auto start scheduled / end expired quests (5.1–5.2)."""
    now = now_kyiv()
    started, ended = [], []
    for q in qdb.list_quests():
        cfg = q.get("config") or {}
        sched = cfg.get("schedule") or {}
        starts = parse_bound(sched.get("starts_at"))
        ends = parse_bound(sched.get("ends_at"))
        if q["status"] == qdb.STATUS_SCHEDULED and (starts is None or starts <= now):
            qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_ACTIVE, published_at=q.get("published_at") or kyiv_now_str())
            started.append(q["id"])
        if q["status"] in {qdb.STATUS_ACTIVE, qdb.STATUS_PAUSED, qdb.STATUS_LIMIT} and ends and now >= ends:
            qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_ENDED, ended_at=kyiv_now_str())
            ended.append(q["id"])
    return {"started": started, "ended": ended}


def preview_card(cfg: dict) -> dict:
    cfg = merge_config(cfg, {})
    return {
        "title": cfg.get("title"),
        "emoji": cfg.get("emoji"),
        "image_path": cfg.get("image_path"),
        "short_description": cfg.get("short_description"),
        "rules_text": cfg.get("rules_text"),
        "reward": cfg.get("reward"),
        "internal_note": None,
    }
