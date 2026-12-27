"""HTTP API for client Mini App quests and admin constructor."""
from __future__ import annotations

import json
import logging

from aiohttp import web

from database_functions.admin_db import get_all_admin_ids
from services.quest_roles import can_edit_drafts, can_finance, can_publish, is_owner

log = logging.getLogger(__name__)


def _admin(request: web.Request, auth_user) -> dict:
    tg = auth_user(request)
    uid = int(tg["id"])
    if uid not in set(get_all_admin_ids() or []) and not is_owner(uid):
        raise web.HTTPForbidden(text=json.dumps({"error": "Немає доступу"}), content_type="application/json")
    return tg


async def api_quests_list(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services.quest_client import client_payload

    tg = _auth_user(request)
    return web.json_response(client_payload(int(tg["id"])))


async def api_quest_detail(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from database_functions import quest_engine_db as qdb
    from database_functions.client_db import get_user
    from services.quest_client import client_quest_card, mark_seen

    tg = _auth_user(request)
    qid = int(request.match_info["quest_id"])
    quest = qdb.get_quest(qid)
    user = get_user(int(tg["id"]))
    if not quest or not user:
        raise web.HTTPNotFound(text=json.dumps({"error": "Не знайдено"}), content_type="application/json")
    card = client_quest_card(quest, user, detail=True)
    if not card:
        raise web.HTTPForbidden(text=json.dumps({"error": "Недоступно"}), content_type="application/json")
    mark_seen(int(tg["id"]), qid)
    return web.json_response(card)


async def api_quest_activate(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services.quest_engine import activate_quest

    tg = _auth_user(request)
    qid = int(request.match_info["quest_id"])
    # T28: ignore client-supplied progress
    result = activate_quest(int(tg["id"]), qid)
    status = 200 if result.get("status") == "ok" else 400
    return web.json_response(result, status=status)


async def api_admin_bootstrap(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from database_functions import quest_engine_db as qdb
    from services.quest_roles import can_finance as _fin

    tg = _admin(request, _auth_user)
    uid = int(tg["id"])
    return web.json_response(
        {
            "user_id": uid,
            "is_owner": is_owner(uid),
            "can_publish": can_publish(uid),
            "can_finance": _fin(uid),
            "quests": qdb.list_quests(),
            "templates": qdb.list_templates(),
            "segments": qdb.list_segments(),
            "settings": {
                "notify_daily_limit": qdb.get_setting("notify_daily_limit", "2"),
                "notify_window_start": qdb.get_setting("notify_window_start", "09:00"),
                "notify_window_end": qdb.get_setting("notify_window_end", "20:00"),
            },
            "suspicions": qdb.list_suspicions(),
        }
    )


async def api_admin_create(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services.quest_admin import create_quest

    tg = _admin(request, _auth_user)
    body = await request.json()
    try:
        q = create_quest(int(tg["id"]), body.get("config") or body)
    except PermissionError:
        raise web.HTTPForbidden(text=json.dumps({"error": "Немає доступу"}), content_type="application/json")
    return web.json_response(q)


async def api_admin_save(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services.quest_admin import save_draft, validate_config, preview_card, max_possible_payout
    from services.quest_audience import preview_audience

    tg = _admin(request, _auth_user)
    qid = int(request.match_info["quest_id"])
    body = await request.json()
    try:
        q = save_draft(int(tg["id"]), qid, body.get("config") or body)
    except PermissionError:
        raise web.HTTPForbidden(text=json.dumps({"error": "Немає доступу"}), content_type="application/json")
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=404)
    cfg = q.get("config") or {}
    want_preview = bool(body.get("preview", True))
    aud = preview_audience(cfg.get("audience") or {}) if want_preview else []
    audience_size = len(aud) if want_preview else None
    return web.json_response(
        {
            "quest": q,
            "errors": validate_config(cfg),
            "preview": preview_card(cfg),
            "audience": [
                {"user_id": x.get("user_id"), "name": x.get("name") or ""}
                for x in aud[:80]
            ],
            "audience_size": audience_size,
            "payout": max_possible_payout(cfg, audience_size or 0) if want_preview else None,
        }
    )


async def api_admin_audit(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from database_functions import quest_engine_db as qdb

    _admin(request, _auth_user)
    qid = int(request.match_info["quest_id"])
    return web.json_response({"items": qdb.list_audit(qid)})


async def api_admin_image(request: web.Request) -> web.Response:
    from pathlib import Path

    from webapp_server import WEBAPP_DIR, _auth_user
    from database_functions import quest_engine_db as qdb
    from services.quest_admin import save_draft

    tg = _admin(request, _auth_user)
    qid = int(request.match_info["quest_id"])
    quest = qdb.get_quest(qid)
    if not quest:
        raise web.HTTPNotFound(text=json.dumps({"error": "Не знайдено"}), content_type="application/json")
    reader = await request.multipart()
    field = await reader.next()
    if field is None or field.name != "file":
        return web.json_response({"error": "Потрібен файл зображення"}, status=400)
    raw = await field.read(decode=False)
    if not raw or len(raw) > 2_500_000:
        return web.json_response({"error": "Зображення має бути до 2.5 МБ"}, status=400)
    filename = (field.filename or "card.jpg").lower()
    ext = None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = ".png"
    elif raw.startswith(b"\xff\xd8"):
        ext = ".jpg"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext = ".webp"
    elif filename.endswith(".png"):
        ext = ".png"
    elif filename.endswith(".webp"):
        ext = ".webp"
    elif filename.endswith(".jpg") or filename.endswith(".jpeg"):
        ext = ".jpg"
    if ext not in {".jpg", ".png", ".webp"}:
        return web.json_response({"error": "Дозволені JPG, PNG або WEBP"}, status=400)
    dest_dir = Path(WEBAPP_DIR) / "assets" / "quests"
    dest_dir.mkdir(parents=True, exist_ok=True)
    for old in dest_dir.glob(f"{qid}.*"):
        if old.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            old.unlink(missing_ok=True)
    dest = dest_dir / f"{qid}{ext}"
    dest.write_bytes(raw)
    path = f"/static/assets/quests/{qid}{ext}"
    saved = save_draft(int(tg["id"]), qid, {"image_path": path})
    return web.json_response({"ok": True, "image_path": path, "quest": saved})


async def api_admin_action(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from database_functions import quest_engine_db as qdb
    from services import quest_admin as qa
    from services.quest_engine import bind_receipt_to_user, manual_adjust, on_receipt_refund

    tg = _admin(request, _auth_user)
    uid = int(tg["id"])
    qid = int(request.match_info["quest_id"])
    body = await request.json()
    action = str(body.get("action") or "")
    try:
        if action == "publish":
            if not can_publish(uid):
                raise PermissionError("owner_required")
            return web.json_response(qa.publish_quest(uid, qid))
        if action == "submit":
            return web.json_response(qa.submit_for_approval(uid, qid))
        if action == "testing":
            return web.json_response({"quest": qa.start_testing(uid, qid)})
        if action == "duplicate":
            return web.json_response(qa.duplicate_quest(uid, qid))
        if action == "pause":
            return web.json_response(qa.pause_quest(uid, qid, extend_end=bool(body.get("extend_end"))))
        if action == "resume":
            return web.json_response(qa.resume_quest(uid, qid))
        if action == "end":
            return web.json_response(qa.end_quest(uid, qid))
        if action == "archive":
            return web.json_response(qa.archive_quest(uid, qid))
        if action == "extend":
            return web.json_response(qa.extend_quest(uid, qid, str(body.get("ends_at") or "")))
        if action == "budget":
            return web.json_response(qa.increase_budget(uid, qid, float(body.get("budget_uah") or 0)))
        if action == "delete":
            ok = qdb.delete_draft(qid)
            return web.json_response({"ok": ok})
        if action == "adjust":
            return web.json_response(
                manual_adjust(
                    quest_id=qid,
                    user_id=int(body["user_id"]),
                    actor_user_id=uid,
                    reason=str(body.get("reason") or ""),
                    progress=body.get("progress"),
                    reward_uah=body.get("reward_uah"),
                )
            )
        if action == "bind":
            return web.json_response(
                bind_receipt_to_user(str(body.get("transaction_id")), int(body["user_id"]), uid)
            )
        if action == "refund":
            return web.json_response(
                on_receipt_refund(str(body.get("transaction_id")), partial_products=body.get("products"))
            )
        if action == "save_template":
            tid = qdb.save_template(str(body.get("name") or "Шаблон"), body.get("config") or {}, uid)
            return web.json_response({"id": tid})
        if action == "save_segment":
            sid = qdb.save_segment(str(body.get("name") or "Сегмент"), body.get("filters") or {}, uid)
            return web.json_response({"id": sid})
    except PermissionError:
        return web.json_response({"error": "Публікація лише для Олександра або Роксолани"}, status=403)
    except Exception as exc:
        log.exception("admin quest action")
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"error": "unknown_action"}, status=400)


async def api_admin_stats(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services.quest_analytics import dashboard, export_csv, participants_table, quest_metrics
    from services.quest_roles import can_finance as _fin

    tg = _admin(request, _auth_user)
    uid = int(tg["id"])
    qid = request.rel_url.query.get("quest_id")
    fmt = request.rel_url.query.get("format")
    if fmt == "csv":
        if not _fin(uid):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "Немає доступу до фінансової аналітики"}),
                content_type="application/json",
            )
        text = export_csv(int(qid) if qid else None)
        return web.Response(text=text, content_type="text/csv")
    if qid:
        data = quest_metrics(int(qid))
        if not _fin(uid):
            for k in ("cogs", "gross_profit", "kraftyky_spent", "kraftyky_burned"):
                data[k] = "недоступно"
        data["participants"] = participants_table(int(qid))
        return web.json_response(data)
    return web.json_response(dashboard())


async def api_admin_catalog(request: web.Request) -> web.Response:
    from webapp_server import _auth_user
    from services import poster

    _admin(request, _auth_user)
    try:
        products = poster.get_products() or []
        categories = poster.get_categories() or []
        spots = poster.get_spots() or []
    except Exception as exc:
        return web.json_response({"error": str(exc), "products": [], "categories": [], "spots": []})
    return web.json_response(
        {
            "products": [
                {
                    "product_id": p.get("product_id"),
                    "name": p.get("product_name"),
                    "category_id": p.get("menu_category_id") or p.get("category_id"),
                    "modifications": p.get("modifications") or p.get("group_modifications") or [],
                }
                for p in products
            ],
            "categories": [
                {"category_id": c.get("category_id"), "name": c.get("category_name") or c.get("name")}
                for c in categories
            ],
            "spots": [{"spot_id": s.get("spot_id"), "name": s.get("spot_name")} for s in spots],
        }
    )


def register_quest_routes(app: web.Application) -> None:
    app.router.add_get("/api/quests", api_quests_list)
    app.router.add_get("/api/quests/{quest_id}", api_quest_detail)
    app.router.add_post("/api/quests/{quest_id}/activate", api_quest_activate)
    app.router.add_get("/api/admin/quests", api_admin_bootstrap)
    app.router.add_post("/api/admin/quests", api_admin_create)
    app.router.add_post("/api/admin/quests/{quest_id}", api_admin_save)
    app.router.add_post("/api/admin/quests/{quest_id}/action", api_admin_action)
    app.router.add_get("/api/admin/quests/{quest_id}/audit", api_admin_audit)
    app.router.add_post("/api/admin/quests/{quest_id}/image", api_admin_image)
    app.router.add_get("/api/admin/quests-stats", api_admin_stats)
    app.router.add_get("/api/admin/poster-catalog", api_admin_catalog)
