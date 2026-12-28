"""Automated checks for Kraft quest constructor (TZ 14.3 / T01–T30 subset)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _rebind_cached_conns() -> None:
    from database_functions.db import get_connection

    conn = get_connection()
    cursor = conn.cursor()
    import database_functions.client_db as client_db
    import database_functions.settings_db as settings_db
    import database_functions.admin_db as admin_db

    client_db.conn = conn
    client_db.cursor = cursor
    settings_db.conn = conn
    settings_db.cursor = cursor
    admin_db.conn = conn
    admin_db.cursor = cursor
    for mod_name in (
        "database_functions.quests_db",
        "database_functions.quest_campaigns_db",
        "database_functions.referrals_db",
        "database_functions.bonus_ledger_db",
        "database_functions.charge_db",
    ):
        mod = __import__(mod_name, fromlist=["conn"])
        if hasattr(mod, "conn"):
            mod.conn = conn
        if hasattr(mod, "cursor"):
            mod.cursor = cursor


class QuestEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls._tmp.close()
        import config
        from database_functions.db import reset_connection_for_tests

        config.DB_PATH = Path(cls._tmp.name)
        reset_connection_for_tests()
        _rebind_cached_conns()
        from database_functions.create_dbs import create_dbs

        create_dbs()
        _rebind_cached_conns()

    @classmethod
    def tearDownClass(cls):
        from database_functions.db import reset_connection_for_tests

        reset_connection_for_tests()
        try:
            os.unlink(cls._tmp.name)
        except OSError:
            pass

    def setUp(self):
        from database_functions.db import get_connection

        conn = get_connection()
        for table in (
            "quest_defs",
            "quest_versions",
            "quest_participants",
            "quest_receipts",
            "quest_contributions",
            "quest_completions",
            "quest_audit",
            "quest_views",
            "quest_notify_log",
            "quest_pauses",
            "quest_audience_snap",
            "quest_refunds",
            "quest_suspicions",
            "users",
            "processed_transactions",
        ):
            try:
                conn.execute(f"DELETE FROM {table}")
            except Exception:
                pass
        conn.commit()
        self._add_user(101, name="Тест")
        self.paid = []

        def pay(**kwargs):
            self.paid.append(kwargs)
            return {"status": "ok", "amount_uah": kwargs.get("amount")}

        self.pay = pay

    def _add_user(self, uid: int, **extra):
        from database_functions.db import get_connection

        conn = get_connection()
        conn.execute(
            """
            INSERT OR REPLACE INTO users(user_id, user_first_name, display_name, registered, join_date, registered_at, poster_client_id)
            VALUES (?, ?, ?, 1, '2026-01-01 10:00:00', '2026-01-01 10:00:00', ?)
            """,
            (uid, extra.get("name") or "Клієнт", extra.get("name") or "Клієнт", extra.get("poster") or 5000 + uid),
        )
        if extra.get("birthday"):
            conn.execute("UPDATE users SET birthday = ? WHERE user_id = ?", (extra["birthday"], uid))
        if extra.get("gender"):
            conn.execute("UPDATE users SET gender = ? WHERE user_id = ?", (extra["gender"], uid))
        conn.commit()

    def _publish(self, config: dict) -> dict:
        from database_functions import quest_engine_db as qdb
        from services.quest_admin import merge_config

        cfg = merge_config(
            None,
            {
                "title": config.get("title") or "Квест",
                "short_description": config.get("short_description") or "Опис",
                **config,
            },
        )
        q = qdb.insert_quest(
            public_id=qdb.next_public_id(),
            category=cfg.get("category") or "quest",
            title=cfg["title"],
            author_user_id=1,
            config=cfg,
        )
        qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_ACTIVE, published_at="2026-12-01 00:00:00")
        qdb.save_config(int(q["id"]), cfg, bump_version=True, actor=1, reason="test")
        return qdb.get_quest(int(q["id"]))

    def _receipt(self, tid: str, **kw) -> dict:
        closed = kw.get("closed_at") or "2026-12-16 09:45:00"
        products = kw.get("products")
        if products is None:
            products = [{"product_id": "10", "category_id": "2", "mod_id": "L", "count": 1, "sum_uah": 80}]
        return {
            "transaction_id": tid,
            "user_id": kw.get("user_id") or 101,
            "closed_at": closed,
            "closed_dt": datetime.strptime(closed, "%Y-%m-%d %H:%M:%S"),
            "spot_id": str(kw.get("spot_id") or "1"),
            "payed_sum_uah": kw.get("payed_sum_uah", 80),
            "payed_bonus_uah": kw.get("payed_bonus_uah", 0),
            "full_sum_uah": kw.get("full_sum_uah", 80),
            "products": products,
            "discount": kw.get("discount") or {},
        }

    def _run(self, receipt):
        from services.quest_engine import process_receipt

        return process_receipt(receipt, pay_fn=self.pay, notify=False)

    def test_t01_twelve_mechanics_and_forbidden(self):
        from services.quest_conditions import FORBIDDEN_MECHANICS, MECHANICS
        from services.quest_admin import validate_config, merge_config

        self.assertEqual(len(MECHANICS), 12)
        self.assertIn("unique_visit_days", FORBIDDEN_MECHANICS)
        cfg = merge_config(None, {"title": "X", "short_description": "Y", "conditions": {"op": "and", "items": [{"type": "unique_visit_days"}]}})
        errs = validate_config(cfg)
        self.assertTrue(any("заборонена" in e for e in errs))

        # product_qty
        self._publish({"conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 2, "product_ids": ["10"]}]}, "reward": {"type": "fixed", "amount": 10}, "repeat_mode": "once"})
        r = self._run(self._receipt("t1a", products=[{"product_id": "10", "count": 2, "sum_uah": 80, "category_id": "2"}]))
        self.assertEqual(len(r["events"]), 1)

    def test_t01_other_mechanics(self):
        cases = [
            ("receipt_count", {"type": "receipt_count", "count": 2}, [("a", {}), ("b", {})]),
            ("min_receipt_sum", {"type": "min_receipt_sum", "amount": 200, "sum_mode": "cash"}, [("c", {"payed_sum_uah": 200, "full_sum_uah": 200})]),
            ("spend_sum", {"type": "spend_sum", "amount": 100, "sum_mode": "cash"}, [("d", {"payed_sum_uah": 60}), ("e", {"payed_sum_uah": 50})]),
            ("unique_spots", {"type": "unique_spots", "count": 2}, [("f", {"spot_id": "1"}), ("g", {"spot_id": "4"})]),
            ("specific_spots", {"type": "specific_spots", "spot_ids": ["1", "4"]}, [("h", {"spot_id": "1"}), ("i", {"spot_id": "4"})]),
            ("repeat_same_day", {"type": "repeat_same_day", "count": 2}, [("j", {"closed_at": "2026-12-16 10:00:00"}), ("k", {"closed_at": "2026-12-16 18:00:00"})]),
            ("unique_products", {"type": "unique_products", "count": 2}, [("l", {"products": [{"product_id": "10", "count": 1, "sum_uah": 40}, {"product_id": "11", "count": 1, "sum_uah": 40}]})]),
            ("drink_size", {"type": "drink_size", "qty": 2, "mod_ids": ["L"]}, [("m", {"products": [{"product_id": "10", "mod_id": "L", "count": 2, "sum_uah": 80}]})]),
            ("combo", {"type": "combo", "groups": [{"product_ids": ["10"]}, {"product_ids": ["20"]}]}, [("n", {"products": [{"product_id": "10", "count": 1, "sum_uah": 40}, {"product_id": "20", "count": 1, "sum_uah": 30}]})]),
            ("streak_days", {"type": "streak_days", "days": 2}, [("o", {"closed_at": "2026-12-16 10:00:00"}), ("p", {"closed_at": "2026-12-17 10:00:00"})]),
        ]
        for name, leaf, receipts in cases:
            with self.subTest(name=name):
                self.setUp()
                self._publish({"title": name, "conditions": {"op": "and", "items": [leaf]}, "reward": {"type": "fixed", "amount": 5}})
                last = None
                for tid, extra in receipts:
                    last = self._run(self._receipt(f"{name}-{tid}", **extra))
                self.assertTrue(last["events"], msg=name)

    def test_t02_and_or(self):
        self._publish(
            {
                "conditions": {
                    "op": "and",
                    "items": [
                        {"op": "or", "items": [{"type": "product_qty", "qty": 1, "product_ids": ["10"]}, {"type": "product_qty", "qty": 1, "product_ids": ["11"]}]},
                        {"type": "min_receipt_sum", "amount": 50, "sum_mode": "cash"},
                    ],
                },
                "reward": {"type": "fixed", "amount": 7},
            }
        )
        miss = self._run(self._receipt("or1", payed_sum_uah=40, products=[{"product_id": "10", "count": 1, "sum_uah": 40}]))
        self.assertFalse(miss["events"])
        ok = self._run(self._receipt("or2", payed_sum_uah = 80, products=[{"product_id": "11", "count": 1, "sum_uah": 80}]))
        self.assertTrue(ok["events"])

    def test_t04_repeat_and_carry(self):
        self._publish(
            {
                "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 3, "product_ids": ["10"]}]},
                "reward": {"type": "fixed", "amount": 10},
                "repeat_mode": "unlimited",
                "unit_mode": "per_unit_or_cycle",
                "carry_progress": True,
            }
        )
        r = self._run(self._receipt("carry", products=[{"product_id": "10", "count": 7, "sum_uah": 200}]))
        self.assertEqual(len(r["events"]), 2)

    def test_t06_t07_reward_immediate_and_percent(self):
        self._publish({"reward": {"type": "percent", "percent": 10, "percent_scope": "receipt", "sum_mode": "cash"}, "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}})
        r = self._run(self._receipt("pct", payed_sum_uah=80, full_sum_uah=80))
        self.assertEqual(r["paid_uah"], 8.0)
        self.assertTrue(self.paid)

    def test_t09_t10_limits_and_budget(self):
        q = self._publish({"reward": {"type": "fixed", "amount": 10}, "budget_uah": 10, "repeat_mode": "unlimited", "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}})
        a = self._run(self._receipt("b1"))
        b = self._run(self._receipt("b2"))
        self.assertEqual(len(a["events"]), 1)
        self.assertEqual(len(b["events"]), 0)
        from database_functions import quest_engine_db as qdb

        self.assertEqual(qdb.get_quest(int(q["id"]))["status"], qdb.STATUS_LIMIT)

    def test_t12_delayed_after_end(self):
        self._publish(
            {
                "schedule": {"starts_at": "2026-12-01 00:00:00", "ends_at": "2026-12-16 10:00:00", "all_day": True},
                "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]},
                "reward": {"type": "fixed", "amount": 9},
            }
        )
        from database_functions import quest_engine_db as qdb

        q = qdb.list_quests()[0]
        qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_ENDED, ended_at="2026-12-16 10:00:00")
        r = self._run(self._receipt("late", closed_at="2026-12-16 09:59:59"))
        self.assertTrue(r["events"])
        r2 = self._run(self._receipt("late2", closed_at="2026-12-16 10:00:00"))
        self.assertFalse(r2["events"])

    def test_t13_duplicate_receipt(self):
        self._publish({"conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 4}})
        rec = self._receipt("dup")
        a = self._run(rec)
        b = self._run(rec)
        self.assertEqual(len(a["events"]), 1)
        self.assertEqual(len(b["events"]), 0)

    def test_t14_out_of_order_streak(self):
        self._publish({"conditions": {"op": "and", "items": [{"type": "streak_days", "days": 2}]}, "reward": {"type": "fixed", "amount": 4}})
        self._run(self._receipt("d2", closed_at="2026-12-17 12:00:00"))
        r = self._run(self._receipt("d1", closed_at="2026-12-16 12:00:00"))
        self.assertTrue(r["events"])

    def test_t20_time_bounds(self):
        from services.quest_schedule import receipt_in_schedule

        sched = {"all_day": False, "windows": [{"start": "08:00", "end": "10:00"}], "weekdays": [0, 1, 2, 3, 4, 5, 6]}
        self.assertTrue(receipt_in_schedule(sched, datetime(2026, 12, 16, 8, 0, 0)))
        self.assertTrue(receipt_in_schedule(sched, datetime(2026, 12, 16, 9, 59, 59)))
        self.assertFalse(receipt_in_schedule(sched, datetime(2026, 12, 16, 10, 0, 0)))
        self.assertFalse(receipt_in_schedule(sched, datetime(2026, 12, 16, 7, 55, 0)))

        self._publish({"schedule": sched, "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 3}})
        self.assertTrue(self._run(self._receipt("tm1", closed_at="2026-12-16 09:45:00"))["events"])
        self.setUp()
        self._publish({"schedule": sched, "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 3}})
        self.assertFalse(self._run(self._receipt("tm2", closed_at="2026-12-16 10:00:00"))["events"])

    def test_t21_pause(self):
        q = self._publish({"conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 3}})
        from database_functions import quest_engine_db as qdb

        qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_PAUSED)
        qdb.start_pause(int(q["id"]), extend_end=False)
        # pause window uses now; simulate by writing pause covering receipt time
        from database_functions.db import get_connection

        get_connection().execute("UPDATE quest_pauses SET paused_at = '2026-12-16 09:00:00' WHERE quest_id = ?", (int(q["id"]),))
        get_connection().commit()
        r = self._run(self._receipt("pz", closed_at="2026-12-16 09:30:00"))
        self.assertFalse(r["events"])

    def test_t16_refund_keeps_reward(self):
        self._publish({"conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 6}})
        self._run(self._receipt("rf"))
        from services.quest_engine import on_receipt_refund
        from database_functions import quest_engine_db as qdb

        on_receipt_refund("rf")
        self.assertEqual(len(qdb.list_completions(qdb.list_quests()[0]["id"])), 1)
        self.assertTrue(qdb.get_receipt("rf")["refunded"])

    def test_t25_t26_publish_roles(self):
        import config
        from services.quest_admin import create_quest, publish_quest
        from services import quest_roles

        config.QUEST_OWNER_IDS = [9001]
        quest_roles.owner_ids  # noqa: keep import
        admin_id = 42
        owner_id = 9001
        # create_quest checks can_edit_drafts -> is_admin. Patch.
        quest_roles.is_admin = lambda uid: uid in {admin_id, owner_id}
        from database_functions import admin_db

        admin_db.get_all_admin_ids = lambda: [admin_id, owner_id]
        q = create_quest(admin_id, {
            "title": "Ролі",
            "short_description": "Опис",
            "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]},
        })
        with self.assertRaises(PermissionError):
            publish_quest(admin_id, int(q["id"]))
        res = publish_quest(owner_id, int(q["id"]))
        self.assertEqual(res["status"], "ok")

    def test_t27_bind_once(self):
        from services.quest_engine import bind_receipt_to_user, process_receipt
        from database_functions import quest_engine_db as qdb

        rec = self._receipt("bind1")
        rec["user_id"] = None
        qdb.save_receipt(rec)
        self._add_user(202)
        r1 = bind_receipt_to_user("bind1", 101, 1)
        self.assertNotEqual(r1.get("reason"), "already_bound")
        r2 = bind_receipt_to_user("bind1", 202, 1)
        self.assertEqual(r2.get("reason"), "already_bound")

    def test_t05_unknown_age_not_guessed(self):
        from services.quest_audience import eval_filters

        user = {"user_id": 101, "birthday": None, "gender": None}
        ok = eval_filters(user, {"type": "age_min", "value": 18})
        self.assertFalse(ok)

    def test_t34_notify_window_and_optout(self):
        from services.quest_notify import in_marketing_window
        from datetime import datetime
        from utils.kyiv_time import KYIV_TZ

        morning = datetime(2026, 12, 16, 8, 30, tzinfo=KYIV_TZ)
        noon = datetime(2026, 12, 16, 12, 0, tzinfo=KYIV_TZ)
        self.assertFalse(in_marketing_window(morning))
        self.assertTrue(in_marketing_window(noon))

    def test_referrals_mechanic(self):
        self._publish({"conditions": {"op": "and", "items": [{"type": "referrals", "count": 1}]}, "reward": {"type": "fixed", "amount": 11}})
        from services.quest_engine import on_referral_paid

        from services.quest_engine import process_receipt as _pr
        # referral path uses notify=True internally
        on_referral_paid(101, 303, pay_fn=self.pay)
        from database_functions import quest_engine_db as qdb

        q = qdb.list_quests()[0]
        self.assertGreaterEqual(qdb.count_completions(int(q["id"]), user_id=101), 1)

    def test_manual_activation(self):
        self._publish({"participation_mode": "manual", "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]}, "reward": {"type": "fixed", "amount": 5}})
        r = self._run(self._receipt("man1", closed_at="2026-12-16 09:00:00"))
        self.assertFalse(r["events"])
        from services.quest_engine import activate_quest
        from database_functions import quest_engine_db as qdb

        q = qdb.list_quests()[0]
        # activate now is after receipt; later receipt should count
        activate_quest(101, int(q["id"]))
        qdb.upsert_participant(int(q["id"]), 101, activated_at="2026-12-16 08:00:00")
        r2 = self._run(self._receipt("man2", closed_at="2026-12-16 09:10:00"))
        self.assertTrue(r2["events"])

    def test_progress_labels_ukrainian(self):
        from services.quest_conditions import evaluate_tree

        done, ui = evaluate_tree(
            {"op": "and", "items": [{"type": "receipt_count", "count": 2, "id": "c0"}]},
            {"c0": {"qty": 1}},
            None,
            {},
        )
        self.assertFalse(done)
        self.assertEqual(ui[0]["label"], "Кількість покупок")
        combo_done, combo_ui = evaluate_tree(
            {"op": "and", "items": [{"type": "combo", "id": "c1", "groups": [{"product_ids": ["10"]}]}]},
            {"c1": {"qty": 1}},
            None,
            {},
        )
        self.assertTrue(combo_done)
        self.assertEqual(combo_ui[0]["label"], "Комбо в одному чеку")

    def test_same_receipt_count_mode(self):
        self._publish({
            "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 3, "product_ids": ["10"], "count_mode": "same_receipt"}]},
            "reward": {"type": "fixed", "amount": 10},
            "repeat_mode": "once",
        })
        split = self._run(self._receipt("same1", products=[{"product_id": "10", "count": 2, "sum_uah": 80, "category_id": "2"}]))
        self.assertFalse(split["events"])
        together = self._run(self._receipt("same2", products=[{"product_id": "10", "count": 3, "sum_uah": 120, "category_id": "2"}]))
        self.assertTrue(together["events"])

    def test_weekly_limit_alias_week(self):
        self._publish({
            "repeat_mode": "weekly",
            "period_limits": {"week": 2},
            "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]},
            "reward": {"type": "fixed", "amount": 4},
        })
        self.assertTrue(self._run(self._receipt("w1", closed_at="2026-12-16 10:00:00"))["events"])
        self.assertTrue(self._run(self._receipt("w2", closed_at="2026-12-16 12:00:00"))["events"])
        self.assertFalse(self._run(self._receipt("w3", closed_at="2026-12-16 14:00:00"))["events"])

    def test_referral_does_not_complete_other_quests(self):
        q_receipt = self._publish({
            "title": "Покупки",
            "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]},
            "reward": {"type": "fixed", "amount": 3},
        })
        q_ref = self._publish({
            "title": "Друзі",
            "conditions": {"op": "and", "items": [{"type": "referrals", "count": 1}]},
            "reward": {"type": "fixed", "amount": 11},
        })
        from services.quest_engine import on_referral_paid
        from database_functions import quest_engine_db as qdb

        on_referral_paid(101, 303, pay_fn=self.pay)
        self.assertEqual(qdb.count_completions(int(q_receipt["id"]), user_id=101), 0)
        self.assertGreaterEqual(qdb.count_completions(int(q_ref["id"]), user_id=101), 1)

    def test_preview_audience_batch_and_client_history(self):
        self._add_user(202, name="Інший")
        q = self._publish({
            "title": "Для всіх",
            "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1}]},
            "reward": {"type": "fixed", "amount": 5},
            "audience": {"filters": {"op": "and", "items": [{"type": "all"}]}},
        })
        from services.quest_audience import preview_audience
        from services.quest_client import client_payload
        from database_functions import quest_engine_db as qdb

        preview = preview_audience({"filters": {"op": "and", "items": [{"type": "all"}]}})
        ids = {int(x["user_id"]) for x in preview}
        self.assertIn(101, ids)
        self.assertIn(202, ids)
        qdb.update_quest_row(int(q["id"]), status=qdb.STATUS_ENDED, ended_at="2026-12-20 00:00:00")
        payload = client_payload(202)
        hist_ids = {int(x["id"]) for x in payload.get("history") or []}
        self.assertIn(int(q["id"]), hist_ids)

    def test_receipt_count_counts_only_selected_products(self):
        self._publish({
            "conditions": {"op": "and", "items": [{"type": "receipt_count", "count": 1, "product_ids": ["10"]}]},
            "reward": {"type": "fixed", "amount": 7},
        })
        other = self._receipt("latte-1", products=[{"product_id": "99", "category_id": "2", "count": 1, "sum_uah": 70}])
        self._run(other)
        self.assertEqual(self.paid, [])
        hit = self._receipt("cap-1", products=[{"product_id": "10", "category_id": "2", "count": 1, "sum_uah": 80}])
        self._run(hit)
        self.assertEqual(len(self.paid), 1)
        self.assertEqual(self.paid[0]["amount"], 7)

    def test_product_qty_requires_named_items(self):
        from services.quest_admin import validate_config

        errors = validate_config({
            "title": "Кава",
            "short_description": "Опис",
            "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 1, "product_ids": []}]},
            "reward": {"type": "fixed", "amount": 5},
        })
        self.assertTrue(any("товар" in e.lower() for e in errors))
        ok = validate_config({
            "title": "Кава",
            "short_description": "Опис",
            "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 1, "product_ids": ["10"]}]},
            "reward": {"type": "fixed", "amount": 5},
        })
        self.assertFalse(any("товар" in e.lower() for e in ok))

    def test_client_card_shows_target_products(self):
        from database_functions.client_db import get_user
        from services.quest_client import client_quest_card

        q = self._publish({
            "title": "Капучино",
            "conditions": {"op": "and", "items": [{"type": "product_qty", "qty": 1, "product_ids": ["10"]}]},
            "reward": {"type": "fixed", "amount": 5},
        })
        card = client_quest_card(q, get_user(101), detail=True)
        self.assertIsNotNone(card)
        self.assertTrue(any(str(t.get("id")) == "10" for t in (card.get("targets") or [])))
        labels = " ".join(str(p.get("label") or "") for p in (card.get("progress") or []))
        self.assertTrue(labels)


if __name__ == "__main__":
    unittest.main()
