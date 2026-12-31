"""Period tokens, gift text rendering, and loyalty period stats."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class StatsPeriodTests(unittest.TestCase):
    def test_presets_and_range(self):
        from utils.stats_period import bounds, period_from_token

        all_p = period_from_token("all")
        self.assertEqual(all_p["kind"], "all")
        self.assertEqual(bounds(all_p), (None, None))

        day = period_from_token("day:20261231")
        self.assertEqual(day["start"], date(2026, 12, 31))
        start, end = bounds(day)
        self.assertEqual(start, "2026-12-31 00:00:00")
        self.assertEqual(end, "2027-01-01 00:00:00")

        rng = period_from_token("rng:20261231:20261201")
        self.assertEqual(rng["start"], date(2026, 12, 1))
        self.assertEqual(rng["end"], date(2026, 12, 31))

    def test_gift_message_placeholders(self):
        from database_functions.settings_db import render_gift_message

        text = render_gift_message(20, "Оля", "Вітаємо, {name}! +{amount}")
        self.assertIn("Оля", text)
        self.assertIn("20", text)
        evil = render_gift_message(5, "<b>x</b>", "<i>{name}</i>")
        self.assertNotIn("<i>", evil)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", evil)


class LoyaltyPeriodStatsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls._tmp.close()
        import config
        from database_functions.db import reset_connection_for_tests

        config.DB_PATH = Path(cls._tmp.name)
        reset_connection_for_tests()
        from database_functions.create_dbs import create_dbs

        create_dbs()
        from database_functions.db import get_connection

        conn = get_connection()
        import database_functions.loyalty_stats_db as loyalty_stats_db
        import database_functions.settings_db as settings_db
        import database_functions.admin_db as admin_db

        loyalty_stats_db.conn = conn
        loyalty_stats_db.cursor = conn.cursor()
        settings_db.conn = conn
        settings_db.cursor = conn.cursor()
        admin_db.cursor = conn.cursor()

    @classmethod
    def tearDownClass(cls):
        from database_functions.db import reset_connection_for_tests

        reset_connection_for_tests()
        try:
            os.unlink(cls._tmp.name)
        except OSError:
            pass

    def test_period_counts_receipts_in_window(self):
        from database_functions.db import get_connection
        from database_functions.loyalty_stats_db import get_loyalty_period_stats
        from database_functions.settings_db import mark_transaction_processed

        conn = get_connection()
        conn.execute("DELETE FROM processed_transactions")
        conn.commit()
        mark_transaction_processed(
            "t1",
            poster_client_id=1,
            telegram_user_id=101,
            payed_sum_uah=80,
            bonus_uah=1,
            date_close="2026-12-30 12:00:00",
        )
        mark_transaction_processed(
            "t2",
            poster_client_id=1,
            telegram_user_id=101,
            payed_sum_uah=50,
            bonus_uah=1,
            date_close="2026-12-31 09:00:00",
        )
        day = get_loyalty_period_stats("2026-12-31 00:00:00", "2027-01-01 00:00:00")
        self.assertEqual(day["purchases"], 1)
        self.assertEqual(day["payed_uah"], 50)
        all_time = get_loyalty_period_stats(None, None)
        self.assertEqual(all_time["purchases"], 2)


if __name__ == "__main__":
    unittest.main()
