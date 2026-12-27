from database_functions.client_db import create_table
from database_functions.links_db import create_table_links
from database_functions.admin_db import create_admins_table, init_superadmin
from database_functions.settings_db import create_settings_table
from database_functions.charge_db import migrate_loyalty_columns
from database_functions.quests_db import create_quests_tables
from database_functions.referrals_db import create_referrals_table
from database_functions.promo_menu_db import create_promo_menu_table
from database_functions.spots_db import create_spots_table
from database_functions.wallet_passes_db import create_wallet_passes_tables
from database_functions.bonus_ledger_db import create_bonus_ledger_tables
from database_functions.mailing_jobs_db import create_mailing_jobs_tables
from database_functions.anomaly_alerts_db import create_anomaly_alerts_tables
from database_functions.quest_campaigns_db import create_quest_campaigns_tables
from database_functions.quest_engine_db import create_quest_engine_tables
from config import administrators


def create_dbs():
    create_table()
    create_settings_table()
    migrate_loyalty_columns()
    create_quests_tables()
    create_quest_campaigns_tables()
    create_quest_engine_tables()
    create_referrals_table()
    create_promo_menu_table()
    create_spots_table()
    create_table_links()
    create_admins_table()
    create_wallet_passes_tables()
    create_bonus_ledger_tables()
    create_mailing_jobs_tables()
    create_anomaly_alerts_tables()

    if administrators:
        superadmin_id = administrators[0]
        init_superadmin(superadmin_id)

