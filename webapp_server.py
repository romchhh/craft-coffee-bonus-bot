"""Mini App HTTP server + JSON API for Крафт Кава."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web

from config import (
    APPLE_WALLET_SECRET,
    BOT_USERNAME,
    POSTER_APP_SECRET,
    WEBAPP_DEV,
    WEBAPP_HOST,
    WEBAPP_PORT,
    WEBAPP_URL,
    WELCOME_BONUS_UAH,
    token as BOT_TOKEN,
)
from database_functions.settings_db import get_support_username
from database_functions.client_db import get_user, update_user_birthday
from utils.kyiv_time import kyiv_now_str
from services.quest_bonuses import grant_birthday_bonus, maybe_grant_annual_birthday, quests_payload
from services.quests import birthday_can_edit, birthday_has_value
from database_functions.settings_db import (
    get_welcome_bonus_uah,
    list_bonus_accruals_for_user,
    list_purchases_for_user,
    update_purchase_details,
)
from services import apple_wallet, google_wallet, poster
from services import poster_media
from services.menu_visibility import category_visible, product_visible
from services.poster_cache import get_cached as poster_get_cached
from services.loyalty import process_closed_transaction
from services.charge_loyalty import build_loyalty_ui, get_cashback_percent_for_user
from services.poster_client_cache import get_client_cached, invalidate_client
from services.telegram_webapp_auth import parse_telegram_user
import aiohttp as aiohttp_client
import hashlib as hashlib_std

log = logging.getLogger(__name__)
WEBAPP_DIR = Path(__file__).resolve().parent / "webapp"
AVATAR_CACHE = Path("cache/avatars")
AVATAR_CACHE.mkdir(parents=True, exist_ok=True)
BRAND_LOGO_PATH = WEBAPP_DIR / "assets" / "brand-logo.png"
_LOGO_CACHE_HEADERS = {"Cache-Control": "public, max-age=604800, immutable"}


def _webapp_base() -> str:
    return (WEBAPP_URL or "").rstrip("/")


def _public_page_context() -> dict[str, str]:
    from Content.locations import INSTAGRAM_URL

    base = _webapp_base()
    username = (BOT_USERNAME or "").strip().lstrip("@")
    bot_url = f"https://t.me/{username}" if username else "#"
    support_user = get_support_username()
    support_url = f"https://t.me/{support_user}"
    logo_url = f"{base}/logo.png" if base else "/logo.png"
    rules_url = f"{base}/rules" if base else "/rules"
    privacy_url = f"{base}/privacy" if base else "/privacy"
    return {
        "BOT_URL": bot_url,
        "INSTAGRAM_URL": INSTAGRAM_URL,
        "SUPPORT_URL": support_url,
        "SUPPORT_LABEL": f"@{support_user}",
        "LOGO_URL": logo_url,
        "RULES_URL": rules_url,
        "PRIVACY_URL": privacy_url,
    }


def _render_public_html(filename: str) -> str:
    template = (WEBAPP_DIR / filename).read_text(encoding="utf-8")
    for key, value in _public_page_context().items():
        template = template.replace("{{" + key + "}}", value)
    return template


def _init_data_from_request(request: web.Request) -> str:
    """Accept Telegram initData only from headers (never from URL/query)."""
    auth = (request.headers.get("Authorization") or "").strip()
    if auth.lower().startswith("tma "):
        return auth[4:].strip()
    return (request.headers.get("X-Telegram-Init-Data") or "").strip()


def _auth_user(request: web.Request) -> dict:
    if not BOT_TOKEN:
        log.error("webapp auth: TOKEN не задано в .env")
        raise web.HTTPUnauthorized(
            text=json.dumps({"error": "Сервер не налаштовано (немає TOKEN)"}),
            content_type="application/json",
        )

    init_data = _init_data_from_request(request)
    tg_user = parse_telegram_user(init_data, BOT_TOKEN, max_age_sec=86400)
    if tg_user:
        return tg_user
    if WEBAPP_DEV:
        dev_id = request.rel_url.query.get("dev_user_id")
        if dev_id:
            return {"id": int(dev_id)}
    if not init_data:
        log.debug("webapp auth: немає initData")
        err = "Відкрий мініап з кнопки «Картка» в Telegram"
    else:
        log.info("webapp auth: невалідний підпис initData")
        err = "Не вдалося перевірити сесію Telegram. Закрий і відкрий мініап знову"
    raise web.HTTPUnauthorized(
        text=json.dumps({"error": err}),
        content_type="application/json",
    )


async def index(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "index.html")


async def quests_page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "index.html")


async def admin_quests_page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "admin-quests.html")


async def birthday_page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "birthday.html")


async def privacy_page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "privacy.html")


async def rules_page(_request: web.Request) -> web.FileResponse:
    return web.FileResponse(WEBAPP_DIR / "rules.html")


async def about_page(_request: web.Request) -> web.Response:
    return web.Response(
        text=_render_public_html("about.html"),
        content_type="text/html",
        charset="utf-8",
    )


async def support_page(_request: web.Request) -> web.Response:
    return web.Response(
        text=_render_public_html("support.html"),
        content_type="text/html",
        charset="utf-8",
    )


async def public_logo(_request: web.Request) -> web.FileResponse:
    if not BRAND_LOGO_PATH.is_file():
        raise web.HTTPNotFound(text="Logo not found")
    return web.FileResponse(BRAND_LOGO_PATH, headers=_LOGO_CACHE_HEADERS)


async def api_meta(_request: web.Request) -> web.Response:
    """Public mini-app meta (bot link for registration)."""
    username = (BOT_USERNAME or "").strip().lstrip("@")
    bot_url = f"https://t.me/{username}" if username else None
    from Content.locations import INSTAGRAM_URL

    base = _webapp_base()
    ctx = _public_page_context()
    return web.json_response(
        {
            "bot_username": username or None,
            "bot_url": bot_url,
            "start_url": f"{bot_url}?start=card" if bot_url else None,
            "instagram_url": INSTAGRAM_URL,
            "privacy_url": ctx["PRIVACY_URL"],
            "rules_url": ctx["RULES_URL"],
            "company_url": f"{base}/about" if base else "/about",
            "support_url": f"{base}/support" if base else "/support",
            "logo_url": ctx["LOGO_URL"],
        }
    )


def _cached_avatar_path(user_id: int) -> Path | None:
    cached = list(AVATAR_CACHE.glob(f"{user_id}.*"))
    return cached[0] if cached else None


async def _fetch_telegram_avatar(user_id: int, *, force: bool = False) -> Path | None:
    """Download avatar from Telegram Bot API into local cache."""
    if not BOT_TOKEN:
        return None
    cached = _cached_avatar_path(user_id)
    if cached and not force:
        age = datetime.now().timestamp() - cached.stat().st_mtime
        if age < 86400:
            return cached

    try:
        timeout = aiohttp_client.ClientTimeout(total=4, connect=2)
        async with aiohttp_client.ClientSession(timeout=timeout) as session:
            async with session.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getUserProfilePhotos",
                params={"user_id": user_id, "limit": 1},
            ) as resp:
                data = await resp.json()
            photos = (((data or {}).get("result") or {}).get("photos") or [])
            if not photos:
                return cached
            best = max(photos[0], key=lambda p: p.get("file_size") or 0)
            file_id = best["file_id"]

            async with session.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getFile",
                params={"file_id": file_id},
            ) as resp:
                file_info = await resp.json()
            file_path = ((file_info or {}).get("result") or {}).get("file_path")
            if not file_path:
                return cached

            async with session.get(
                f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}",
            ) as resp:
                if resp.status != 200:
                    return cached
                body = await resp.read()

        ext = Path(file_path).suffix or ".jpg"
        out = AVATAR_CACHE / f"{user_id}{ext}"
        for old in AVATAR_CACHE.glob(f"{user_id}.*"):
            if old != out:
                old.unlink(missing_ok=True)
        out.write_bytes(body)
        return out
    except Exception as exc:
        log.warning("avatar fetch failed for %s: %s", user_id, exc)
        return cached


def _run_birthday_side_effects(user_id: int) -> None:
    """Poster birthday grants — never call on the aiohttp event loop."""
    try:
        db_user = get_user(user_id)
        if not db_user:
            return
        if db_user.get("birthday") and not db_user.get("birthday_bonus_given"):
            grant_birthday_bonus(
                int(user_id),
                int(db_user["poster_client_id"]) if db_user.get("poster_client_id") else None,
            )
        maybe_grant_annual_birthday(int(user_id))
    except Exception as exc:
        log.warning("birthday side-effects user=%s: %s", user_id, exc)


def _validate_birthday_iso(raw: str) -> str:
    try:
        parsed = datetime.strptime(str(raw).strip(), "%Y-%m-%d").date()
    except ValueError:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "Некоректна дата. Формат: РРРР-ММ-ДД"}),
            content_type="application/json",
        )
    today = date.today()
    try:
        youngest = date(today.year - 10, today.month, today.day)
        oldest = date(today.year - 90, today.month, today.day)
    except ValueError:
        youngest = date(today.year - 10, today.month, min(today.day, 28))
        oldest = date(today.year - 90, today.month, min(today.day, 28))
    if parsed < oldest or parsed > youngest:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "Вік має бути від 10 до 90 років"}),
            content_type="application/json",
        )
    return parsed.strftime("%Y-%m-%d")


async def api_update_birthday(request: web.Request) -> web.Response:
    tg_user = _auth_user(request)
    db_user = get_user(tg_user["id"])
    if not db_user or not db_user.get("registered"):
        return web.json_response({"error": "Не зареєстровано"}, status=404)

    try:
        body = await request.json()
    except json.JSONDecodeError:
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "Некоректний JSON"}),
            content_type="application/json",
        )

    birthday = _validate_birthday_iso(body.get("birthday") or "")
    already = birthday_has_value(db_user.get("birthday"))
    if already and not birthday_can_edit(db_user):
        raise web.HTTPBadRequest(
            text=json.dumps(
                {"error": "Редагування дати народження більше недоступне (минуло 10 хвилин)"}
            ),
            content_type="application/json",
        )

    client_id = db_user.get("poster_client_id")
    if client_id:
        try:
            poster.update_client(client_id, birthday=birthday)
        except Exception as exc:
            log.warning("poster birthday update failed user=%s: %s", tg_user["id"], exc)
            raise web.HTTPBadGateway(
                text=json.dumps({"error": "Не вдалося оновити дату в касі. Спробуй пізніше"}),
                content_type="application/json",
            )

    # First save starts the 10-minute edit window; corrections keep the original timestamp.
    update_user_birthday(int(tg_user["id"]), birthday, record_set_at=not already)
    bonus_added = 0.0
    db_user = get_user(tg_user["id"]) or {}
    if not db_user.get("birthday_bonus_given"):
        try:
            bonus_added = grant_birthday_bonus(int(tg_user["id"]), client_id)
        except Exception:
            raise web.HTTPBadGateway(
                text=json.dumps(
                    {"error": "Дату зберегли, але Крафтики нарахувати не вдалося. Спробуй пізніше"}
                ),
                content_type="application/json",
            )
    if client_id:
        invalidate_client(client_id)
    return web.json_response(
        {"ok": True, "birthday": birthday, "bonus_added": bonus_added, "quests": quests_payload(int(tg_user["id"]))}
    )


async def api_me(request: web.Request) -> web.Response:
    """Fast Mini App bootstrap — never block the event loop on Poster/Telegram."""
    tg_user = _auth_user(request)
    db_user = get_user(tg_user["id"])
    if not db_user or not db_user.get("registered"):
        return web.json_response({"error": "Не зареєстровано"}, status=404)

    tg_id = int(tg_user["id"])
    bonus = None
    bonus_stale = False
    birthday = db_user.get("birthday")
    card_number = db_user.get("card_number")

    # Instant: last known balance from DB
    if db_user.get("last_known_bonus") is not None:
        try:
            bonus = float(db_user["last_known_bonus"])
            bonus_stale = True
        except (TypeError, ValueError):
            bonus = None

    # Optional short Poster refresh (hard-capped; thread also uses short HTTP timeout)
    if db_user.get("poster_client_id"):
        try:
            client = await asyncio.wait_for(
                asyncio.to_thread(
                    get_client_cached,
                    int(db_user["poster_client_id"]),
                    timeout=3.0,
                ),
                timeout=3.5,
            )
            bonus = poster.from_minor(client.get("bonus"))
            bonus_stale = False
            from database_functions.client_db import set_last_known_bonus

            set_last_known_bonus(tg_id, float(bonus))
            if client.get("birthday") and client["birthday"] not in ("0000-00-00", None, ""):
                birthday = client["birthday"]
            poster_card = (client.get("card_number") or "").strip()
            if poster_card:
                card_number = poster_card
        except Exception as exc:
            log.warning("get_client failed/timeout: %s", exc)
            bonus_stale = True
    if bonus is None:
        bonus = 0.0 if not bonus_stale else None
        if bonus is None and db_user.get("last_known_bonus") is not None:
            try:
                bonus = float(db_user["last_known_bonus"])
            except (TypeError, ValueError):
                bonus = None
            bonus_stale = True

    # Avatar: serve cache instantly; refresh in background (never delay /me)
    photo_url = None
    avatar = _cached_avatar_path(tg_id)
    if avatar:
        exp = int(datetime.now().timestamp()) + 86400
        photo_url = f"/api/avatar?t={_wallet_token(tg_id, exp)}"
    else:
        asyncio.create_task(_fetch_telegram_avatar(tg_id))
    if avatar:
        age = datetime.now().timestamp() - avatar.stat().st_mtime
        if age > 86400:
            asyncio.create_task(_fetch_telegram_avatar(tg_id, force=True))

    # Birthday Poster grants in background — must not stall card open
    schedule_bday = False
    if db_user.get("birthday") and db_user.get("birthday") not in ("0000-00-00", ""):
        if not db_user.get("birthday_bonus_given"):
            schedule_bday = True
        else:
            try:
                bd = datetime.strptime(str(db_user["birthday"])[:10], "%Y-%m-%d")
                now = datetime.now()
                if bd.month == now.month and bd.day == now.day:
                    schedule_bday = True
            except ValueError:
                pass
    if schedule_bday:
        asyncio.create_task(asyncio.to_thread(_run_birthday_side_effects, tg_id))

    loyalty = build_loyalty_ui(tg_id, float(bonus or 0))
    phone_raw = db_user.get("user_phone") or ""
    phone_digits = ""
    phone_id_suffix = ""
    try:
        if phone_raw:
            phone_digits = poster.phone_digits(phone_raw)
            phone_id_suffix = phone_digits[-4:] if len(phone_digits) >= 4 else phone_digits
    except ValueError:
        phone_digits = re.sub(r"\D", "", str(phone_raw))
        phone_id_suffix = phone_digits[-4:] if phone_digits else ""

    card_short_id = (card_number or db_user.get("card_short_id") or "").strip() or None
    if (
        card_number
        and db_user.get("card_short_id") != card_number
        and db_user.get("registered")
    ):
        from database_functions.db import get_connection

        get_connection().execute(
            "UPDATE users SET card_short_id = ?, card_number = ? WHERE user_id = ?",
            (card_number, card_number, db_user["user_id"]),
        )
        get_connection().commit()

    return web.json_response(
        {
            "name": db_user.get("display_name") or db_user.get("user_first_name") or "Гість",
            "phone": phone_raw,
            "phone_id_suffix": phone_id_suffix,
            "phone_digits": phone_digits,
            "birthday": birthday,
            "card_number": card_number,
            "card_short_id": card_short_id,
            "poster_client_id": db_user.get("poster_client_id"),
            "bonus": bonus,
            "bonus_stale": bonus_stale,
            "bonus_unavailable": bonus is None,
            "cashback_percent": get_cashback_percent_for_user(tg_id),
            "personal_cashback_percent": db_user.get("personal_cashback_percent"),
            "bonuses_blocked": bool(int(db_user.get("bonuses_blocked") or 0)),
            "photo_url": photo_url,
            "wallet": apple_wallet.status(),
            "google_wallet": google_wallet.status(),
            "loyalty": loyalty,
            "quests": quests_payload(tg_id),
        }
    )


async def api_avatar(request: web.Request) -> web.Response:
    token = request.rel_url.query.get("t", "")
    user_id = _parse_wallet_token(token)
    if not user_id:
        raise web.HTTPForbidden(text="Forbidden")
    path = await _fetch_telegram_avatar(user_id)
    if not path or not path.exists():
        raise web.HTTPNotFound(text="No avatar")
    ctype = "image/jpeg"
    if path.suffix.lower() == ".png":
        ctype = "image/png"
    elif path.suffix.lower() == ".webp":
        ctype = "image/webp"
    return web.FileResponse(path, headers={"Content-Type": ctype, "Cache-Control": "private, max-age=3600"})


def _media_token(kind: str, item_id: int, exp: int) -> str:
    payload = f"{kind}:{item_id}:{exp}"
    sig = hmac.new(APPLE_WALLET_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _parse_media_token(token: str, kind: str, item_id: int) -> bool:
    try:
        kind_s, id_s, exp_s, sig = token.split(":", 3)
        if kind_s != kind or int(id_s) != int(item_id):
            return False
        exp = int(exp_s)
    except (ValueError, AttributeError):
        return False
    if exp < int(datetime.now().timestamp()):
        return False
    expected = hmac.new(
        APPLE_WALLET_SECRET.encode(),
        f"{kind}:{item_id}:{exp}".encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, sig)


def _poster_media_url(kind: str, item_id: int, exp: int) -> str:
    return f"/api/poster/media?kind={kind}&id={item_id}&t={_media_token(kind, item_id, exp)}"


def _serialize_menu(spot_id_i: int | None) -> dict:
    categories_raw = poster.get_categories()
    cat_by_id = {str(c.get("category_id")): c for c in categories_raw}
    hidden_cats = {
        cid
        for cid, c in cat_by_id.items()
        if str(c.get("category_hidden")) == "1"
    }

    exp = int(datetime.now().timestamp()) + 86400 * 7
    items = []
    for p in poster.get_products(spot_id_i):
        if str(p.get("hidden")) == "1":
            continue
        cat_id = str(p.get("menu_category_id") or "")
        if cat_id in hidden_cats:
            continue
        cat_name = p.get("category_name") or cat_by_id.get(cat_id, {}).get("category_name")
        if not product_visible(p, cat_id, cat_name):
            continue
        price = poster.product_price_uah(p, spot_id_i)
        photo_path = (p.get("photo") or "").strip()
        photo_url = _poster_media_url("p", int(p["product_id"]), exp) if photo_path else None
        items.append(
            {
                "id": int(p.get("product_id")),
                "name": p.get("product_name") or "—",
                "category": p.get("category_name") or "Меню",
                "category_id": cat_id,
                "price": price,
                "photo_url": photo_url,
                "sort_order": int(p.get("sort_order") or 999),
            }
        )

    visible_cat_ids = {str(i["category_id"]) for i in items}

    categories = []
    for c in categories_raw:
        if str(c.get("category_hidden")) == "1":
            continue
        cid_s = str(c.get("category_id"))
        if cid_s not in visible_cat_ids:
            continue
        if not category_visible(cid_s, c.get("category_name")):
            continue
        cid = int(c.get("category_id"))
        photo_path = (c.get("category_photo") or "").strip()
        categories.append(
            {
                "id": str(c.get("category_id")),
                "name": c.get("category_name") or "Меню",
                "photo_url": _poster_media_url("c", cid, exp) if photo_path else None,
                "sort_order": int(c.get("sort_order") or 999),
            }
        )
    categories.sort(key=lambda x: (x["sort_order"], x["name"]))
    items.sort(key=lambda x: (x["category"], x["sort_order"], x["name"]))
    return {"items": items, "categories": categories}


def _build_menu_payload(spot_id_i: int | None) -> dict:
    key = f"menu_web_v3_{spot_id_i if spot_id_i is not None else 'all'}"
    return poster_get_cached(key, lambda: _serialize_menu(spot_id_i))


async def api_poster_media(request: web.Request) -> web.Response:
    kind = (request.rel_url.query.get("kind") or "").strip()
    item_id_s = request.rel_url.query.get("id", "")
    token = request.rel_url.query.get("t", "")
    if kind not in ("p", "c"):
        raise web.HTTPBadRequest(text="Bad kind")
    try:
        item_id = int(item_id_s)
    except ValueError:
        raise web.HTTPBadRequest(text="Bad id")
    if not _parse_media_token(token, kind, item_id):
        raise web.HTTPForbidden(text="Forbidden")

    if kind == "p":
        row = poster.product_by_id(item_id)
        poster_path = (row or {}).get("photo")
    else:
        row = poster.category_by_id(item_id)
        poster_path = (row or {}).get("category_photo")

    if not row or not poster_path:
        raise web.HTTPNotFound(text="Not found")

    path = await asyncio.to_thread(poster_media.ensure_cached, kind, item_id, poster_path)
    if not path or not path.exists():
        raise web.HTTPNotFound(text="Image unavailable")

    ctype = "image/jpeg"
    ext = path.suffix.lower()
    if ext == ".png":
        ctype = "image/png"
    elif ext == ".webp":
        ctype = "image/webp"
    elif ext == ".gif":
        ctype = "image/gif"
    return web.FileResponse(
        path,
        headers={"Content-Type": ctype, "Cache-Control": "public, max-age=86400"},
    )


async def api_spots(request: web.Request) -> web.Response:
    """Venues from admin «📍 Точки» (SQLite spots), never Poster access.getSpots."""
    _auth_user(request)
    from Content.locations import INSTAGRAM_URL, locations_for_api
    from database_functions.spots_db import create_spots_table

    create_spots_table()
    return web.json_response(
        {
            "items": locations_for_api(),
            "instagram_url": INSTAGRAM_URL,
        }
    )


async def api_menu(request: web.Request) -> web.Response:
    """Seasonal / promo drinks from admin panel (not full Poster menu)."""
    _auth_user(request)
    from database_functions import promo_menu_db as promo

    items = []
    for row in promo.list_items(active_only=True):
        items.append(
            {
                "id": int(row["id"]),
                "name": row["title"],
                "category": "Сезонне меню",
                "category_id": "promo",
                "price": float(row["price_uah"] or 0),
                "photo_url": promo.photo_url(row.get("photo_path")),
                "sort_order": int(row.get("sort_order") or 0),
            }
        )
    categories = (
        [{"id": "promo", "name": "Сезонне меню", "photo_url": None, "sort_order": 1}]
        if items
        else []
    )
    return web.json_response({"items": items, "categories": categories})


def _parse_products_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _enrich_tx_items(tx: dict) -> list[dict]:
    items = poster.tx_product_lines(tx)
    if items:
        return items
    tid = poster.transaction_id_from_row(tx)
    if not tid:
        return []
    try:
        full = poster.get_transaction(tid)
        return poster.tx_product_lines(full or {})
    except Exception:
        return []


def _history_bonuses(db_user: dict) -> list[dict]:
    """Factual ops from bonus_ledger (posted). Legacy flags only if ledger empty."""
    from database_functions import bonus_ledger_db as ldb

    bonuses: list[dict] = []
    uid = db_user.get("user_id")
    if uid:
        for row in ldb.list_for_user(int(uid), limit=60):
            amt = float(row.get("amount_uah") or 0)
            if abs(amt) < 0.005:
                continue
            # Purchase cashback/spend already shown on receipt cards
            if row.get("reason") in (ldb.REASON_CASHBACK, ldb.REASON_SPEND):
                continue
            bonuses.append(
                {
                    "date": (row.get("posted_at") or row.get("created_at") or "")[:19]
                    or kyiv_now_str(),
                    "title": ldb.history_title(row),
                    "amount": amt,
                    "reason": row.get("reason"),
                }
            )
    if bonuses:
        return bonuses
    # Do not invent amounts from current settings if flags exist without ledger rows
    if db_user.get("welcome_bonus_given"):
        bonuses.append(
            {
                "date": (db_user.get("join_date") or "")[:19] or kyiv_now_str(),
                "title": "Вітальні Крафтики за реєстрацію",
                "amount": get_welcome_bonus_uah(),
                "legacy": True,
            }
        )
    if db_user.get("birthday_bonus_given"):
        from database_functions.settings_db import get_birthday_bonus_uah

        bonuses.append(
            {
                "date": (db_user.get("last_activity") or "")[:19] or kyiv_now_str(),
                "title": "Крафтики за день народження",
                "amount": get_birthday_bonus_uah(),
                "legacy": True,
            }
        )
    return bonuses


def _history_from_local(tg_id: int) -> dict[str, dict]:
    by_tid: dict[str, dict] = {}
    for row in list_purchases_for_user(tg_id, limit=40):
        tid = str(row.get("transaction_id") or "")
        if not tid:
            continue
        items = _parse_products_json(row.get("products_json"))
        by_tid[tid] = {
            "transaction_id": tid,
            "date": (row.get("date_close") or row.get("processed_at") or "—")[:19],
            "spot": (row.get("spot_name") or "").strip() or "Крафт Кава",
            "sum": float(row.get("payed_sum_uah") or 0),
            "payed": float(row.get("payed_sum_uah") or 0),
            "bonus_spent": float(row.get("bonus_spent_uah") or 0),
            "cashback_uah": float(row.get("bonus_uah") or 0),
            "items": items,
        }
    return by_tid


def _merge_poster_into_history(
    by_tid: dict[str, dict],
    *,
    client_id: int | str,
    accruals_by_tx: dict[str, dict],
    days: int = 14,
) -> None:
    spots = {
        int(s["spot_id"]): s.get("spot_name") or ""
        for s in (poster.get_spots() or [])
        if s.get("spot_id") is not None
    }
    txs = poster.get_transactions_for_client(client_id, days=days, include_products=False)
    for t in sorted(txs, key=lambda x: x.get("date_close_date") or "", reverse=True)[:40]:
        tid = str(t.get("transaction_id") or poster.transaction_id_from_row(t) or "")
        if not tid:
            continue
        acc = accruals_by_tx.get(tid)
        try:
            spot = spots.get(int(t.get("spot_id") or 0), "") or "Крафт Кава"
        except (TypeError, ValueError):
            spot = "Крафт Кава"
        existing = by_tid.get(tid)
        by_tid[tid] = {
            "transaction_id": tid,
            "date": t.get("date_close_date") or (existing or {}).get("date") or "—",
            "spot": spot if spot != "Крафт Кава" else ((existing or {}).get("spot") or spot),
            "sum": poster.from_minor(t.get("sum") or t.get("payed_sum")),
            "payed": poster.from_minor(t.get("payed_sum")),
            "bonus_spent": poster.from_minor(t.get("payed_bonus") or 0),
            "cashback_uah": float(acc.get("bonus_uah") or 0)
            if acc
            else float((existing or {}).get("cashback_uah") or 0),
            "items": list((existing or {}).get("items") or []),
        }


def _backfill_history_items(by_tid: dict[str, dict], *, limit: int = 6) -> None:
    missing = [p for p in by_tid.values() if not p.get("items")][:limit]
    if not missing:
        return
    spots = {
        int(s["spot_id"]): s.get("spot_name") or ""
        for s in (poster.get_spots() or [])
        if s.get("spot_id") is not None
    }
    for p in missing:
        tid = p.get("transaction_id")
        if not tid:
            continue
        try:
            full = poster.get_transaction(tid)
        except Exception:
            continue
        if not full:
            continue
        items = poster.tx_product_lines(full)
        if items:
            p["items"] = items
        if (not p.get("spot") or p.get("spot") == "Крафт Кава") and full.get("spot_id"):
            try:
                sid = int(full.get("spot_id") or 0)
                p["spot"] = spots.get(sid) or p.get("spot") or "Крафт Кава"
            except (TypeError, ValueError):
                pass
        close = full.get("date_close_date") or full.get("date_close")
        if close and (not p.get("date") or p.get("date") == "—"):
            p["date"] = str(close)[:19]
        try:
            update_purchase_details(
                tid,
                products_json=json.dumps(items, ensure_ascii=False) if items else None,
                spot_id=int(full.get("spot_id") or 0) or None,
                spot_name=p.get("spot") if p.get("spot") != "Крафт Кава" else None,
                date_close=str(close)[:19] if close else None,
            )
        except Exception:
            pass


async def api_history(request: web.Request) -> web.Response:
    """Purchase history for mini-app.

    Default: local DB only (instant).
    ?sync=1: also pull recent Poster receipts (short timeout) + product names.
    """
    tg_user = _auth_user(request)
    db_user = get_user(tg_user["id"])
    if not db_user:
        return web.json_response({"purchases": [], "bonuses": [], "source": "empty"})

    tg_id = int(tg_user["id"])
    client_id = db_user.get("poster_client_id")
    want_sync = str(request.rel_url.query.get("sync") or "").strip() in ("1", "true", "yes")

    accruals_by_tx: dict[str, dict] = {}
    for acc in list_bonus_accruals_for_user(tg_id, limit=80):
        tid = str(acc.get("transaction_id") or "")
        if tid:
            accruals_by_tx[tid] = acc

    by_tid = _history_from_local(tg_id)
    source = "local"
    synced = False

    if want_sync and client_id:
        try:
            await asyncio.wait_for(
                asyncio.to_thread(
                    _merge_poster_into_history,
                    by_tid,
                    client_id=client_id,
                    accruals_by_tx=accruals_by_tx,
                    days=14,
                ),
                timeout=6,
            )
            synced = True
            source = "local+poster"
        except asyncio.TimeoutError:
            log.warning("history sync timeout user=%s", tg_id)
        except Exception as exc:
            log.warning("history sync: %s", exc)

        try:
            await asyncio.wait_for(
                asyncio.to_thread(_backfill_history_items, by_tid, limit=5),
                timeout=5,
            )
        except Exception as exc:
            log.debug("history items backfill: %s", exc)
    elif not want_sync:
        # Fire-and-forget: cache product names for next open (does not delay response)
        missing = [p for p in by_tid.values() if not p.get("items")][:4]
        if missing:
            snapshot = {str(r["transaction_id"]): dict(r) for r in missing if r.get("transaction_id")}

            async def _bg_backfill() -> None:
                try:
                    await asyncio.to_thread(lambda: _backfill_history_items(snapshot, limit=4))
                except Exception:
                    pass

            asyncio.create_task(_bg_backfill())

    purchases = sorted(
        by_tid.values(),
        key=lambda p: str(p.get("date") or ""),
        reverse=True,
    )[:40]

    return web.json_response(
        {
            "purchases": purchases,
            "bonuses": _history_bonuses(db_user),
            "source": source,
            "synced": synced,
        }
    )


def _wallet_token(user_id: int, exp: int) -> str:
    payload = f"{user_id}:{exp}"
    sig = hmac.new(APPLE_WALLET_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _parse_wallet_token(token: str) -> int | None:
    try:
        user_id_s, exp_s, sig = token.split(":", 2)
        user_id = int(user_id_s)
        exp = int(exp_s)
    except (ValueError, AttributeError):
        return None
    if exp < int(datetime.now().timestamp()):
        return None
    expected = hmac.new(
        APPLE_WALLET_SECRET.encode(),
        f"{user_id}:{exp}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    return user_id


async def api_wallet_link(request: web.Request) -> web.Response:
    """Return a short-lived .pkpass URL (for Telegram openLink)."""
    tg_user = _auth_user(request)
    db_user = get_user(tg_user["id"])
    if not db_user or not db_user.get("registered"):
        return web.json_response({"error": "Не зареєстровано"}, status=404)
    if not db_user.get("card_number"):
        return web.json_response({"error": "Немає номера картки"}, status=400)
    if not apple_wallet.is_configured():
        return web.json_response(
            {
                "error": "Apple Wallet ще не налаштовано на сервері. Потрібні сертифікати Pass Type ID з Apple Developer.",
                "configured": False,
            },
            status=503,
        )
    if not WEBAPP_URL:
        return web.json_response({"error": "WEBAPP_URL не задано"}, status=503)

    exp = int(datetime.now().timestamp()) + 300  # 5 min
    token = _wallet_token(int(tg_user["id"]), exp)
    url = f"{WEBAPP_URL}/api/wallet/apple.pkpass?t={token}"
    return web.json_response({"url": url, "expires_in": 300})


async def api_wallet_google_link(request: web.Request) -> web.Response:
    """Return Google Wallet «Save» URL (syncs loyalty object + JWT)."""
    tg_user = _auth_user(request)
    db_user = get_user(tg_user["id"])
    if not db_user or not db_user.get("registered"):
        return web.json_response({"error": "Не зареєстровано"}, status=404)
    if not db_user.get("card_number"):
        return web.json_response({"error": "Немає номера картки"}, status=400)
    if not google_wallet.is_configured():
        return web.json_response(
            {
                "error": "Google Wallet ще не налаштовано на сервері.",
                "configured": False,
            },
            status=503,
        )

    bonus = 0.0
    if db_user.get("poster_client_id"):
        try:
            bonus = poster.get_client_bonus_uah(db_user["poster_client_id"])
        except Exception:
            pass

    name = db_user.get("display_name") or db_user.get("user_first_name") or "Гість"
    try:
        url = await asyncio.to_thread(
            google_wallet.create_save_link,
            db_user["card_number"],
            name,
            bonus,
        )
    except google_wallet.GoogleWalletError as exc:
        log.warning("google wallet: %s", exc)
        return web.json_response(
            {"error": "Google Wallet тимчасово недоступний. Спробуй пізніше."},
            status=503,
        )
    except ModuleNotFoundError as exc:
        if "google" in str(exc):
            log.error("google-auth not installed on server")
            return web.json_response(
                {
                    "error": "Google Wallet на сервері не налаштовано: встановіть залежності "
                    "(pip install -r requirements.txt).",
                },
                status=503,
            )
        raise
    except Exception as exc:
        log.exception("google wallet link")
        return web.json_response(
            {"error": "Не вдалося підготувати Google Wallet. Спробуй пізніше."},
            status=500,
        )

    return web.json_response({"url": url})


def _build_user_pkpass(db_user: dict, *, prefer_cached_bonus: bool = False) -> bytes:
    from database_functions import wallet_passes_db as wdb

    user_id = int(db_user["user_id"])
    serial = wdb.serial_for_user(db_user)
    pass_row = wdb.ensure_pass_record(user_id, serial)
    bonus = None
    if prefer_cached_bonus and pass_row.get("last_bonus") is not None:
        bonus = float(pass_row["last_bonus"])
    if bonus is None and db_user.get("poster_client_id"):
        try:
            bonus = float(poster.get_client_bonus_uah(db_user["poster_client_id"]) or 0)
            wdb.set_pass_bonus(serial, bonus)
        except Exception:
            if pass_row.get("last_bonus") is not None:
                bonus = float(pass_row["last_bonus"])
            else:
                bonus = 0.0
    if bonus is None:
        bonus = 0.0
    return apple_wallet.create_pkpass(
        serial=serial,
        name=db_user.get("display_name") or db_user.get("user_first_name") or "Гість",
        card_number=db_user["card_number"],
        phone=db_user.get("user_phone"),
        bonus=bonus,
        authentication_token=pass_row["auth_token"],
    )


def _apple_pass_auth(request: web.Request, serial: str) -> dict | None:
    """Validate Authorization: ApplePass <token> against stored pass auth."""
    from database_functions import wallet_passes_db as wdb

    auth = (request.headers.get("Authorization") or "").strip()
    if not auth.lower().startswith("applepass "):
        return None
    token = auth[10:].strip()
    row = wdb.get_pass_by_serial(serial)
    if not row or not hmac.compare_digest(str(row.get("auth_token") or ""), token):
        return None
    return row


async def api_wallet_pkpass(request: web.Request) -> web.Response:
    token = request.rel_url.query.get("t", "")
    user_id = _parse_wallet_token(token)
    if not user_id:
        return web.json_response({"error": "Посилання недійсне або прострочене"}, status=403)

    db_user = get_user(user_id)
    if not db_user or not db_user.get("registered") or not db_user.get("card_number"):
        return web.json_response({"error": "Картку не знайдено"}, status=404)

    try:
        pkpass = await asyncio.to_thread(_build_user_pkpass, db_user)
    except apple_wallet.AppleWalletError as exc:
        log.warning("apple wallet: %s", exc)
        return web.json_response(
            {"error": "Apple Wallet тимчасово недоступний. Спробуй пізніше."},
            status=503,
        )
    except Exception as exc:
        log.exception("pkpass")
        return web.json_response(
            {"error": "Не вдалося створити pass. Спробуй пізніше."},
            status=500,
        )

    return web.Response(
        body=pkpass,
        headers={
            "Content-Type": "application/vnd.apple.pkpass",
            "Content-Disposition": 'attachment; filename="craft-coffee.pkpass"',
            "Cache-Control": "no-store",
        },
    )


async def apple_wallet_register(request: web.Request) -> web.Response:
    """POST /wallet/apple/v1/devices/{deviceLibraryIdentifier}/registrations/{passTypeIdentifier}/{serialNumber}"""
    from config import APPLE_PASS_TYPE_ID
    from database_functions import wallet_passes_db as wdb

    device_id = request.match_info["deviceLibraryIdentifier"]
    pass_type = request.match_info["passTypeIdentifier"]
    serial = request.match_info["serialNumber"]
    if APPLE_PASS_TYPE_ID and pass_type != APPLE_PASS_TYPE_ID:
        return web.Response(status=401)
    pass_row = _apple_pass_auth(request, serial)
    if not pass_row:
        return web.Response(status=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    push_token = (body.get("pushToken") or "").strip()
    if not push_token:
        return web.Response(status=400)
    created = wdb.register_device(
        device_library_id=device_id,
        push_token=push_token,
        pass_type_id=pass_type,
        serial_number=serial,
        user_id=int(pass_row["user_id"]),
    )
    return web.Response(status=201 if created else 200)


async def apple_wallet_unregister(request: web.Request) -> web.Response:
    from config import APPLE_PASS_TYPE_ID
    from database_functions import wallet_passes_db as wdb

    device_id = request.match_info["deviceLibraryIdentifier"]
    pass_type = request.match_info["passTypeIdentifier"]
    serial = request.match_info["serialNumber"]
    if APPLE_PASS_TYPE_ID and pass_type != APPLE_PASS_TYPE_ID:
        return web.Response(status=401)
    if not _apple_pass_auth(request, serial):
        return web.Response(status=401)
    wdb.unregister_device(
        device_library_id=device_id,
        pass_type_id=pass_type,
        serial_number=serial,
    )
    return web.Response(status=200)


async def apple_wallet_device_serials(request: web.Request) -> web.Response:
    """GET …/devices/{id}/registrations/{passTypeId}?passesUpdatedSince=tag"""
    from config import APPLE_PASS_TYPE_ID
    from database_functions import wallet_passes_db as wdb

    device_id = request.match_info["deviceLibraryIdentifier"]
    pass_type = request.match_info["passTypeIdentifier"]
    if APPLE_PASS_TYPE_ID and pass_type != APPLE_PASS_TYPE_ID:
        log.warning("apple wallet serials: bad pass type %s", pass_type)
        return web.Response(status=401)
    since = request.rel_url.query.get("passesUpdatedSince")
    serials = wdb.list_serials_for_device(
        device_id, pass_type, passes_updated_since=since or None
    )
    if not serials:
        log.info(
            "apple wallet serials: device=%s since=%s → 204",
            device_id[:12],
            since,
        )
        return web.Response(status=204)

    last_tag = ""
    tags = []
    for s in serials:
        row = wdb.get_pass_by_serial(s)
        if row and row.get("updated_tag"):
            tags.append(row["updated_tag"])
    if tags:
        last_tag = max(tags)
    else:
        from utils.kyiv_time import kyiv_now_str

        last_tag = kyiv_now_str().replace(" ", "T")
    log.info(
        "apple wallet serials: device=%s since=%s → %s tag=%s",
        device_id[:12],
        since,
        serials,
        last_tag,
    )
    return web.json_response({"lastUpdated": last_tag, "serialNumbers": serials})


async def apple_wallet_get_pass(request: web.Request) -> web.Response:
    """GET /wallet/apple/v1/passes/{passTypeIdentifier}/{serialNumber}"""
    from config import APPLE_PASS_TYPE_ID
    from database_functions import wallet_passes_db as wdb

    pass_type = request.match_info["passTypeIdentifier"]
    serial = request.match_info["serialNumber"]
    if APPLE_PASS_TYPE_ID and pass_type != APPLE_PASS_TYPE_ID:
        return web.Response(status=401)
    pass_row = _apple_pass_auth(request, serial)
    if not pass_row:
        log.warning("apple wallet get pass: unauthorized serial=%s", serial)
        return web.Response(status=401)

    # If-Modified-Since: Apple echoes our Last-Modified / updated_tag
    ims = (request.headers.get("If-Modified-Since") or "").strip()
    tag = str(pass_row.get("updated_tag") or "")
    if ims and tag and ims == tag:
        log.info("apple wallet get pass: serial=%s → 304", serial)
        return web.Response(status=304)

    db_user = get_user(pass_row["user_id"])
    if not db_user or not db_user.get("card_number"):
        return web.Response(status=404)
    try:
        # Prefer cached balance so PassKit never waits on Poster (avoids nginx 502)
        pkpass = await asyncio.to_thread(
            _build_user_pkpass, db_user, prefer_cached_bonus=True
        )
    except Exception:
        log.exception("apple wallet get pass serial=%s", serial)
        return web.Response(status=500)

    # Re-read tag in case sync bumped it while building
    fresh = wdb.get_pass_by_serial(serial) or pass_row
    log.info(
        "apple wallet get pass: serial=%s bonus=%s → 200",
        serial,
        fresh.get("last_bonus"),
    )
    return web.Response(
        body=pkpass,
        headers={
            "Content-Type": "application/vnd.apple.pkpass",
            "Last-Modified": str(fresh.get("updated_tag") or tag),
            "Cache-Control": "no-store",
        },
    )


async def apple_wallet_log(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        logs = body.get("logs") if isinstance(body, dict) else None
        if logs:
            # Only keep recent / interesting lines to avoid log spam
            for line in logs[-5:]:
                log.info("apple wallet device: %s", line)
        else:
            log.info("apple wallet device log: %s", body)
    except Exception:
        pass
    return web.Response(status=200)


async def poster_webhook(request: web.Request) -> web.Response:
    """
    Poster webhook. Set this URL in the cabinet:
      {WEBAPP_URL}/webhook/poster
    Enable entities: transaction, client_payed_sum.
    """
    try:
        payload = await request.json()
    except Exception:
        return web.json_response({"status": "accept"})

    if POSTER_APP_SECRET:
        verify_original = payload.get("verify")
        check = [
            str(payload.get("account", "")),
            str(payload.get("object", "")),
            str(payload.get("object_id", "")),
            str(payload.get("action", "")),
        ]
        if "data" in payload and payload["data"] is not None:
            check.append(str(payload["data"]))
        check.append(str(payload.get("time", "")))
        check.append(POSTER_APP_SECRET)
        calc = hashlib_std.md5(";".join(check).encode()).hexdigest()
        if calc != verify_original:
            log.warning("Poster webhook bad verify")
            return web.json_response({"status": "accept"})

    obj = payload.get("object")
    action = payload.get("action")
    object_id = payload.get("object_id")

    # Receipt close: transaction changed/closed or client_payed_sum
    should_process = False
    transaction_id = None

    if obj == "transaction" and action in ("changed", "closed", "added"):
        transaction_id = object_id
        should_process = True
    elif obj == "client_payed_sum":
        # sometimes transaction_id is in data
        data = payload.get("data") or {}
        if isinstance(data, dict):
            transaction_id = data.get("transaction_id") or data.get("order_id") or object_id
        else:
            transaction_id = object_id
        should_process = True

    if should_process and transaction_id:
        try:
            from main import bot
            result = await process_closed_transaction(transaction_id, bot=bot)
            log.info("loyalty webhook tx=%s result=%s", transaction_id, result)
            # Refund / change of a receipt that already qualified a referral
            if result.get("status") == "skip" and result.get("reason") == "already_processed":
                from services.referrals import review_transaction_for_referral

                rev = review_transaction_for_referral(str(transaction_id))
                if rev.get("status") != "skip":
                    log.info("referral review tx=%s result=%s", transaction_id, rev)
        except Exception:
            log.exception("loyalty webhook failed tx=%s", transaction_id)

    return web.json_response({"status": "accept"})


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/quests", quests_page)
    app.router.add_get("/admin/quests", admin_quests_page)
    app.router.add_get("/birthday", birthday_page)
    app.router.add_get("/privacy", privacy_page)
    app.router.add_get("/rules", rules_page)
    app.router.add_get("/about", about_page)
    app.router.add_get("/support", support_page)
    app.router.add_get("/logo.png", public_logo)
    app.router.add_get("/api/meta", api_meta)
    app.router.add_get("/api/me", api_me)
    app.router.add_post("/api/me/birthday", api_update_birthday)
    app.router.add_get("/api/avatar", api_avatar)
    app.router.add_get("/api/spots", api_spots)
    app.router.add_get("/api/menu", api_menu)
    app.router.add_get("/api/poster/media", api_poster_media)
    app.router.add_get("/api/history", api_history)
    app.router.add_get("/api/wallet/link", api_wallet_link)
    app.router.add_get("/api/wallet/google/link", api_wallet_google_link)
    app.router.add_get("/api/wallet/apple.pkpass", api_wallet_pkpass)
    # PassKit web service (Apple Wallet live updates)
    app.router.add_post(
        "/wallet/apple/v1/devices/{deviceLibraryIdentifier}/registrations/{passTypeIdentifier}/{serialNumber}",
        apple_wallet_register,
    )
    app.router.add_delete(
        "/wallet/apple/v1/devices/{deviceLibraryIdentifier}/registrations/{passTypeIdentifier}/{serialNumber}",
        apple_wallet_unregister,
    )
    app.router.add_get(
        "/wallet/apple/v1/devices/{deviceLibraryIdentifier}/registrations/{passTypeIdentifier}",
        apple_wallet_device_serials,
    )
    app.router.add_get(
        "/wallet/apple/v1/passes/{passTypeIdentifier}/{serialNumber}",
        apple_wallet_get_pass,
    )
    app.router.add_post("/wallet/apple/v1/log", apple_wallet_log)
    app.router.add_post("/webhook/poster", poster_webhook)
    from services.quest_api import register_quest_routes

    register_quest_routes(app)
    app.router.add_static("/static/", WEBAPP_DIR, show_index=False)
    return app


async def start_webapp(runner_holder: dict) -> None:
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, WEBAPP_HOST, WEBAPP_PORT)
    await site.start()
    runner_holder["runner"] = runner
    log.info("Mini App server on http://%s:%s", WEBAPP_HOST, WEBAPP_PORT)
    print(f"Mini App server: http://{WEBAPP_HOST}:{WEBAPP_PORT}")


async def stop_webapp(runner_holder: dict) -> None:
    runner = runner_holder.get("runner")
    if runner:
        await runner.cleanup()
