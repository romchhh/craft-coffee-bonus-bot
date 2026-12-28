"""Poster catalog helpers for quest constructor and client cards."""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime

from services.quest_conditions import walk_leaves


def photo_url(kind: str, item_id: int | str, poster_path: str | None) -> str | None:
    if kind not in {"p", "c"} or not str(poster_path or "").strip():
        return None
    try:
        iid = int(item_id)
    except (TypeError, ValueError):
        return None
    from config import APPLE_WALLET_SECRET

    exp = int(datetime.now().timestamp()) + 86400 * 7
    payload = f"{kind}:{iid}:{exp}"
    sig = hmac.new(APPLE_WALLET_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"/api/poster/media?kind={kind}&id={iid}&t={payload}:{sig}"


def load_maps() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict]]:
    try:
        from services import poster

        products = {str(p.get("product_id")): p for p in (poster.get_products() or [])}
        categories = {str(c.get("category_id")): c for c in (poster.get_categories() or [])}
        spots = {str(s.get("spot_id")): s for s in (poster.get_spots() or [])}
        return products, categories, spots
    except Exception:
        return {}, {}, {}


def product_name(pid: str, products: dict[str, dict] | None = None) -> str:
    products = products if products is not None else load_maps()[0]
    row = products.get(str(pid)) or {}
    return str(row.get("product_name") or row.get("name") or pid)


def category_name(cid: str, categories: dict[str, dict] | None = None) -> str:
    categories = categories if categories is not None else load_maps()[1]
    row = categories.get(str(cid)) or {}
    return str(row.get("category_name") or row.get("name") or cid)


def leaf_names(leaf: dict, products: dict | None = None, categories: dict | None = None) -> list[str]:
    if products is None or categories is None:
        products, categories, _spots = load_maps()
    names: list[str] = []
    for pid in leaf.get("product_ids") or []:
        names.append(product_name(str(pid), products))
    for cid in leaf.get("category_ids") or []:
        names.append(category_name(str(cid), categories))
    for group in leaf.get("groups") or []:
        names.extend(leaf_names(group, products, categories))
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _add_target(out: list[dict], seen: set[str], kind: str, item_id: str, products: dict, categories: dict) -> None:
    key = f"{kind}:{item_id}"
    if key in seen:
        return
    seen.add(key)
    if kind == "p":
        row = products.get(str(item_id)) or {}
        out.append(
            {
                "kind": "product",
                "id": str(item_id),
                "name": product_name(str(item_id), products),
                "photo_url": photo_url("p", item_id, row.get("photo")),
                "category_name": row.get("category_name")
                or category_name(str(row.get("menu_category_id") or row.get("category_id") or ""), categories),
            }
        )
        return
    row = categories.get(str(item_id)) or {}
    out.append(
        {
            "kind": "category",
            "id": str(item_id),
            "name": category_name(str(item_id), categories),
            "photo_url": photo_url("c", item_id, row.get("category_photo")),
            "category_name": "",
        }
    )


def _collect_targets(node: dict, products: dict, categories: dict, out: list[dict], seen: set[str]) -> None:
    for pid in node.get("product_ids") or []:
        _add_target(out, seen, "p", str(pid), products, categories)
    for cid in node.get("category_ids") or []:
        _add_target(out, seen, "c", str(cid), products, categories)
    for group in node.get("groups") or []:
        _collect_targets(group, products, categories, out, seen)


def targets_for_config(cfg: dict) -> list[dict]:
    products, categories, _spots = load_maps()
    out: list[dict] = []
    seen: set[str] = set()
    for leaf in walk_leaves((cfg or {}).get("conditions") or {}):
        _collect_targets(leaf, products, categories, out, seen)
    return out


def admin_catalog_payload() -> dict:
    from services import poster

    products = poster.get_products() or []
    categories = poster.get_categories() or []
    spots = poster.get_spots() or []
    cat_by_id = {str(c.get("category_id")): c for c in categories}
    items = []
    for p in products:
        cid = str(p.get("menu_category_id") or p.get("category_id") or "")
        cat = cat_by_id.get(cid) or {}
        items.append(
            {
                "product_id": p.get("product_id"),
                "name": p.get("product_name") or p.get("name"),
                "category_id": p.get("menu_category_id") or p.get("category_id"),
                "category_name": p.get("category_name") or cat.get("category_name") or cat.get("name") or "",
                "photo_url": photo_url("p", p.get("product_id"), p.get("photo")),
                "price": poster.product_price_uah(p),
                "hidden": str(p.get("hidden") or "0") == "1",
                "modifications": p.get("modifications") or p.get("group_modifications") or [],
            }
        )
    items.sort(key=lambda x: (str(x.get("category_name") or ""), str(x.get("name") or "")))
    return {
        "products": items,
        "categories": [
            {
                "category_id": c.get("category_id"),
                "name": c.get("category_name") or c.get("name"),
                "photo_url": photo_url("c", c.get("category_id"), c.get("category_photo")),
            }
            for c in categories
        ],
        "spots": [{"spot_id": s.get("spot_id"), "name": s.get("spot_name")} for s in spots],
    }
