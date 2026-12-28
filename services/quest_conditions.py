"""Evaluate the 12 quest mechanics and AND/OR groups (TZ block 02)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

MECHANICS = (
    "product_qty",
    "receipt_count",
    "min_receipt_sum",
    "spend_sum",
    "combo",
    "unique_spots",
    "specific_spots",
    "streak_days",
    "repeat_same_day",
    "referrals",
    "unique_products",
    "drink_size",
)

MECHANIC_LABELS = {
    "product_qty": "Кількість товарів",
    "receipt_count": "Кількість покупок",
    "min_receipt_sum": "Мінімальна сума чека",
    "spend_sum": "Накопичена сума",
    "combo": "Комбо в одному чеку",
    "unique_spots": "Різні кавʼярні",
    "specific_spots": "Обрані кавʼярні",
    "streak_days": "Дні поспіль",
    "repeat_same_day": "Покупки за день",
    "referrals": "Запрошені друзі",
    "unique_products": "Різні товари",
    "drink_size": "Напої обраного розміру",
}

FORBIDDEN_MECHANICS = frozenset({"unique_visit_days", "distinct_days"})


def _ids(raw) -> set[str]:
    if raw is None:
        return set()
    if isinstance(raw, (str, int)):
        return {str(raw)}
    return {str(x) for x in raw if str(x).strip()}


def _has_item_filter(cond: dict) -> bool:
    return bool(
        _ids(cond.get("product_ids"))
        or _ids(cond.get("category_ids"))
        or _ids(cond.get("mod_ids") or cond.get("modification_ids"))
    )


def _match_product(line: dict, cond: dict) -> bool:
    pids = _ids(cond.get("product_ids"))
    cids = _ids(cond.get("category_ids"))
    mids = _ids(cond.get("mod_ids") or cond.get("modification_ids"))
    if not pids and not cids and not mids:
        return True
    pid = str(line.get("product_id") or "")
    cid = str(line.get("category_id") or "")
    mid = str(line.get("mod_id") or line.get("modification_id") or "")
    ok_p = (not pids) or (pid in pids)
    ok_c = (not cids) or (cid in cids)
    ok_m = (not mids) or (mid in mids)
    # If both product and category specified, match either (admin picked a set)
    if pids and cids:
        return (pid in pids or cid in cids) and ok_m
    return ok_p and ok_c and ok_m


def _allow_line(line: dict, cfg: dict) -> bool:
    discounts = cfg.get("discounts") or {}
    if not discounts.get("allow_promo_items", True) and line.get("is_promo"):
        return False
    return True


def _sum_for(receipt: dict, mode: str) -> float:
    if str(mode or "cash") == "full":
        return float(receipt.get("full_sum_uah") or receipt.get("payed_sum_uah") or 0)
    return float(receipt.get("payed_sum_uah") or 0)


def _qty_matching(receipt: dict, cond: dict, cfg: dict) -> float:
    total = 0.0
    for line in receipt.get("products") or []:
        if not _allow_line(line, cfg):
            continue
        if _match_product(line, cond):
            total += float(line.get("count") or 0)
    return total


def _sum_matching(receipt: dict, cond: dict, cfg: dict) -> float:
    total = 0.0
    for line in receipt.get("products") or []:
        if not _allow_line(line, cfg):
            continue
        if _match_product(line, cond):
            total += float(line.get("sum_uah") or 0)
    return total


def _receipt_matches_items(receipt: dict, cond: dict, cfg: dict) -> bool:
    if not _has_item_filter(cond):
        return True
    return _qty_matching(receipt, cond, cfg) > 0


def empty_progress() -> dict:
    return {
        "qty": 0.0,
        "receipts": [],
        "spend": 0.0,
        "spots": [],
        "spot_hits": {},
        "days": [],
        "products": [],
        "referrals": [],
        "last_receipt_at": None,
        "receipts_by_day": {},
        "units_carry": 0.0,
    }


def apply_receipt_to_progress(
    progress: dict,
    receipt: dict,
    cond: dict,
    cfg: dict,
) -> dict:
    """Mutate a copy of progress with this receipt's contribution for one leaf condition."""
    p = {**empty_progress(), **(progress or {})}
    p["receipts"] = list(p.get("receipts") or [])
    p["spots"] = list(p.get("spots") or [])
    p["days"] = list(p.get("days") or [])
    p["products"] = list(p.get("products") or [])
    p["referrals"] = list(p.get("referrals") or [])
    p["spot_hits"] = dict(p.get("spot_hits") or {})
    p["receipts_by_day"] = dict(p.get("receipts_by_day") or {})

    tid = str(receipt.get("transaction_id") or "")
    closed = str(receipt.get("closed_at") or "")
    day = closed[:10]
    typ = str(cond.get("type") or "")

    if typ != "referrals" and not _receipt_matches_items(receipt, cond, cfg):
        p["last_receipt_at"] = closed or p.get("last_receipt_at")
        return p

    if tid and tid not in p["receipts"]:
        p["receipts"].append(tid)
    if day:
        p["receipts_by_day"][day] = int(p["receipts_by_day"].get(day) or 0) + 1
        if day not in p["days"]:
            p["days"].append(day)
            p["days"].sort()
    spot = str(receipt.get("spot_id") or "")
    if spot:
        if spot not in p["spots"]:
            p["spots"].append(spot)
        p["spot_hits"][spot] = int(p["spot_hits"].get(spot) or 0) + 1

    if typ in {"product_qty", "drink_size"}:
        got = _qty_matching(receipt, cond, cfg)
        if str(cond.get("count_mode") or "any_receipts") == "same_receipt":
            p["qty"] = max(float(p.get("qty") or 0), got)
        else:
            p["qty"] = float(p.get("qty") or 0) + got
    elif typ == "receipt_count":
        p["qty"] = float(len(p["receipts"]))
    elif typ == "spend_sum":
        add = _sum_matching(receipt, cond, cfg) if _has_item_filter(cond) else _sum_for(receipt, cond.get("sum_mode") or cfg.get("sum_mode"))
        p["spend"] = float(p.get("spend") or 0) + add
        p["qty"] = p["spend"]
    elif typ == "unique_spots":
        p["qty"] = float(len(p["spots"]))
    elif typ == "specific_spots":
        wanted = _ids(cond.get("spot_ids"))
        hit = wanted & set(p["spots"])
        p["qty"] = float(len(hit))
    elif typ == "unique_products":
        for line in receipt.get("products") or []:
            if not _allow_line(line, cfg):
                continue
            if cond.get("product_ids") or cond.get("category_ids"):
                if not _match_product(line, cond):
                    continue
            pid = str(line.get("product_id") or "")
            if pid and pid not in p["products"]:
                p["products"].append(pid)
        p["qty"] = float(len(p["products"]))
    elif typ == "streak_days":
        p["qty"] = float(_streak_len(p["days"]))
    elif typ == "repeat_same_day":
        p["qty"] = float(max(p["receipts_by_day"].values()) if p["receipts_by_day"] else 0)
    elif typ == "min_receipt_sum":
        p["qty"] = _sum_for(receipt, cond.get("sum_mode") or cfg.get("sum_mode"))
    elif typ == "combo":
        p["qty"] = 1.0 if _combo_ok(receipt, cond, cfg) else 0.0
    elif typ == "referrals":
        p["qty"] = float(len(p.get("referrals") or []))

    p["last_receipt_at"] = closed or p.get("last_receipt_at")
    return p


def apply_referral(progress: dict, friend_user_id: int) -> dict:
    p = {**empty_progress(), **(progress or {})}
    refs = list(p.get("referrals") or [])
    fid = str(int(friend_user_id))
    if fid not in refs:
        refs.append(fid)
    p["referrals"] = refs
    p["qty"] = float(len(refs))
    return p


def _streak_len(days: list[str]) -> int:
    if not days:
        return 0
    parsed = []
    for d in days:
        try:
            parsed.append(datetime.strptime(d[:10], "%Y-%m-%d").date())
        except ValueError:
            continue
    if not parsed:
        return 0
    parsed = sorted(set(parsed))
    best = cur = 1
    for i in range(1, len(parsed)):
        if parsed[i] == parsed[i - 1] + timedelta(days=1):
            cur += 1
            best = max(best, cur)
        else:
            cur = 1
    return best


def _combo_ok(receipt: dict, cond: dict, cfg: dict) -> bool:
    groups = cond.get("groups") or []
    if not groups:
        return False
    lines = [ln for ln in (receipt.get("products") or []) if _allow_line(ln, cfg)]
    for g in groups:
        if not any(_match_product(ln, g) and float(ln.get("count") or 0) > 0 for ln in lines):
            return False
    return True


def leaf_target(cond: dict) -> float:
    typ = str(cond.get("type") or "")
    if typ in {"product_qty", "drink_size"}:
        return float(cond.get("qty") or cond.get("count") or 1)
    if typ == "receipt_count":
        return float(cond.get("count") or 1)
    if typ == "min_receipt_sum":
        return float(cond.get("amount") or 0)
    if typ == "spend_sum":
        return float(cond.get("amount") or 0)
    if typ == "combo":
        return 1.0
    if typ == "unique_spots":
        return float(cond.get("count") or 1)
    if typ == "specific_spots":
        return float(len(_ids(cond.get("spot_ids"))) or 1)
    if typ == "streak_days":
        return float(cond.get("days") or cond.get("count") or 1)
    if typ == "repeat_same_day":
        return float(cond.get("count") or 2)
    if typ == "referrals":
        return float(cond.get("count") or 1)
    if typ == "unique_products":
        return float(cond.get("count") or 1)
    return 1.0


def leaf_done(progress: dict, cond: dict, receipt: dict | None, cfg: dict) -> bool:
    typ = str(cond.get("type") or "")
    target = leaf_target(cond)
    if typ == "min_receipt_sum":
        if receipt and not _receipt_matches_items(receipt, cond, cfg):
            return False
        if not receipt:
            return float((progress or {}).get("qty") or 0) + 1e-9 >= target
        return _sum_for(receipt, cond.get("sum_mode") or cfg.get("sum_mode")) + 1e-9 >= target
    if typ == "combo":
        if receipt is None:
            return float((progress or {}).get("qty") or 0) + 1e-9 >= 1
        return _combo_ok(receipt, cond, cfg)
    if typ == "drink_size":
        return float((progress or {}).get("qty") or 0) + 1e-9 >= target
    return float((progress or {}).get("qty") or 0) + 1e-9 >= target


def receipt_qualifies_leaf(receipt: dict, cond: dict, cfg: dict) -> bool:
    """Whether this receipt contributes anything to the leaf (for min gap / hours already checked)."""
    typ = str(cond.get("type") or "")
    if typ != "referrals" and not _receipt_matches_items(receipt, cond, cfg):
        return False
    if typ in {"product_qty", "drink_size", "unique_products"}:
        return _qty_matching(receipt, cond, cfg) > 0 or (
            typ == "unique_products" and bool(receipt.get("products")) and not _has_item_filter(cond)
        )
    if typ == "combo":
        return _combo_ok(receipt, cond, cfg)
    if typ == "min_receipt_sum":
        return _sum_for(receipt, cond.get("sum_mode") or cfg.get("sum_mode")) + 1e-9 >= leaf_target(cond)
    if typ == "specific_spots":
        wanted = _ids(cond.get("spot_ids"))
        return (not wanted) or str(receipt.get("spot_id") or "") in wanted
    return True


def walk_leaves(node: dict | None) -> list[dict]:
    if not node:
        return []
    if node.get("type") and node.get("type") not in {"and", "or"}:
        return [node]
    items = node.get("items") or node.get("conditions") or []
    out: list[dict] = []
    for it in items:
        out.extend(walk_leaves(it))
    return out


def evaluate_tree(
    node: dict | None,
    progress_by_leaf: dict[str, dict],
    receipt: dict | None,
    cfg: dict,
) -> tuple[bool, list[dict]]:
    """Return (done, per-leaf UI progress)."""
    ui: list[dict] = []

    def _eval(n: dict | None) -> bool:
        if not n:
            return False
        op = str(n.get("op") or "").lower()
        items = n.get("items") or n.get("conditions")
        if op in {"and", "or"} or (items and not n.get("type")):
            flags = [_eval(it) for it in (items or [])]
            if not flags:
                return False
            return all(flags) if (op or "and") == "and" else any(flags)
        leaf_id = str(n.get("id") or n.get("type") or id(n))
        prog = progress_by_leaf.get(leaf_id) or {}
        done = leaf_done(prog, n, receipt, cfg)
        ui.append(
            {
                "id": leaf_id,
                "type": n.get("type"),
                "progress": float(prog.get("qty") or 0),
                "target": leaf_target(n),
                "done": done,
                "label": n.get("label") or MECHANIC_LABELS.get(str(n.get("type") or ""), n.get("type")),
            }
        )
        return done

    ok = _eval(node or {})
    return ok, ui


def assign_leaf_ids(node: dict | None, prefix: str = "c") -> dict:
    if not node:
        return {"op": "and", "items": []}
    n = dict(node)
    items = n.get("items") or n.get("conditions")
    if items is not None and not n.get("type"):
        n["items"] = [assign_leaf_ids(it, f"{prefix}{i}") for i, it in enumerate(items)]
        n.pop("conditions", None)
        return n
    if n.get("type") in {"and", "or"}:
        n["op"] = n.get("op") or n.get("type")
        n["items"] = [assign_leaf_ids(it, f"{prefix}{i}") for i, it in enumerate(items or [])]
        return n
    n.setdefault("id", prefix)
    return n


def completions_from_progress(progress: dict, cond: dict, *, leftover: bool) -> tuple[int, dict]:
    """How many full cycles fit in numeric leftover progress (4.3)."""
    target = leaf_target(cond)
    qty = float((progress or {}).get("qty") or 0)
    if target <= 0:
        return (1 if qty > 0 else 0), progress
    n = int(qty // target)
    rest = qty - n * target if leftover else qty
    new_p = dict(progress or {})
    if leftover:
        new_p["qty"] = rest
    return n, new_p
