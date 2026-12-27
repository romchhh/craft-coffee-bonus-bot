# Craft Coffee — Telegram loyalty system

Telegram-бот + Mini App для програми лояльності **Craft Coffee** (мережа кав’ярень):
реєстрація, цифрова картка зі штрихкодом, бонуси на балансі, кешбек (Заряд), квести, реферали,
меню та історія покупок через Poster POS.

---

## Технічна характеристика системи

| Параметр | Значення |
|---|---|
| Тип системи | Telegram Bot + Telegram Mini App + HTTP API |
| Мова | Python 3.11+ |
| Бот-фреймворк | aiogram 3.x (long polling) |
| HTTP | aiohttp (Mini App static + JSON API + Poster webhook) |
| БД | SQLite (один файл `database/data.db`, WAL) |
| POS / CRM | Poster API (`joinposter.com`) |
| Часовий пояс | `Europe/Kyiv` для всієї клієнтської логіки |
| Курс балансу | 1 бонус на касі = 1 грн |
| Деплой | один процес: бот + веб на `WEBAPP_HOST:WEBAPP_PORT` |
| Секрети | `.env` (не в git); приклад — `.env.example` |

### Модулі продукту

1. **Реєстрація** — ім’я + телефон лише через «Поділитися контактом» → клієнт Poster + 8-значна картка + вітальні Крафтики **один раз** на номер.
2. **Mini App** — штрихкод, баланс, Заряд/рівень кешбеку, квести, точки, меню, історія, Wallet.
3. **Кешбек (Заряд)** — після закритого чека; % залежить від рівня; до **4 Зарядів/день** (Київ); списання на касі — правила Poster.
4. **Квести / досягнення** — опційно (`QUESTS_ENABLED`); суми в адмінці. Конструктор акцій: `/admin/quests` (див. `QUESTS_HANDOFF.md`).
5. **Реферали** — посилання `?start=ref_<id>` одразу після реєстрації; другу вітальні при реєстрації; запрошувачу винагорода після покупки друга ≥50 грн, з наступної 00:00 Києва; ліміт авто/день, далі черга адміна; `REFERRAL_REWARD_VALID_DAYS` — clawback після закінчення строку.
6. **Адмінка** — статистика, розсилка (лише IsAdmin), посилання, адміни, налаштування, клієнти/Excel, реферали на перевірці.
7. **Інтеграції** — Poster webhook + cron чеків; згоряння Крафтиків (90 днів від останнього нарахування); Apple/Google Wallet.

Детальні правила: **[HANDOFF.md](HANDOFF.md)**.

### Потік даних (чеки → нарахування)

```
Poster (каса) → webhook /webhook/poster  ─┐
                                          ├─→ process_closed_transaction
Loyalty cron (кожні N сек) ───────────────┘
        → кешбек % + quests + реферал (кваліфікація)
        → changeClientBonus у Poster
        → повідомлення в Telegram
Referral grants (після 00:00 Києва) → нарахування запрошувачу
```

### API Mini App (коротко)

| Метод | Шлях | Призначення |
|---|---|---|
| GET | `/` | Mini App UI |
| GET | `/api/meta` | публічні метадані |
| GET | `/api/me` | картка, баланс, Заряд, квести |
| POST | `/api/me/birthday` | дата народження + нарахування профілю |
| GET | `/api/spots` | точки мережі |
| GET | `/api/menu` | меню Poster (відфільтроване) |
| GET | `/api/history` | історія покупок |
| GET | `/api/wallet/*` | Apple Wallet (якщо налаштовано) |
| POST | `/webhook/poster` | webhook Poster |

Авторизація Mini App: Telegram WebApp `initData` (HMAC), лише з заголовка, TTL 24 год.

### Сховище (SQLite)

- `users` — клієнти бота, картка, реферер, Заряд
- `settings` — суми винагород, % кешбеку
- `processed_transactions` — ідемпотентність чеків
- `quest_progress` / `quest_event_log` — квести
- `referrals` — реферальний цикл і статуси
- адміни, посилання, службові таблиці

### Обмеження / залежності

- Потрібен **HTTPS** `WEBAPP_URL` (Telegram Mini App + webhook).
- Баланс гривень — джерело істини в **Poster**; локальна БД тримає стан програми.
- Крафтики згорають через 90 днів без нових нарахувань; реферальні `expires_at` застосовуються (clawback).
- `KRAFT_LOYALTY/` — архів продуктових рішень / прототипів, не runtime.
- Правила для передачі проєкту: `HANDOFF.md`.

---

## Швидкий старт

1. Скопіюй `.env.example` → `.env`, заповни `TOKEN`, `POSTER_TOKEN`, `WEBAPP_URL`, `ADMINISTRATORS`.
2. `pip install -r requirements.txt`
3. `python main.py` або `./start_bot.sh start`

У BotFather вкажи Web App URL = `WEBAPP_URL`.  
У Poster: webhook `{WEBAPP_URL}/webhook/poster` (entities: `transaction`, `client_payed_sum`).

### Google Wallet на проді

1. На сервері в `.env` (той самий каталог, що `main.py`):
   - `WEBAPP_URL=https://craftcoffee.telebots.site`
   - `GOOGLE_APPLICATION_CREDENTIALS=telebots-e-commerce-32f2168188c5.json`
   - `GOOGLE_WALLET_ISSUER_ID` / `GOOGLE_WALLET_CLASS_SUFFIX` (як у `.env.example`)
2. Скопіюй JSON-ключ у корінь проєкту на сервері (файл **не** в git):
   ```bash
   DEPLOY_HOST=user@server DEPLOY_DIR=/opt/craft-coffee-bonus-bot ./scripts/deploy_google_wallet_key.sh
   ```
3. `pip install -r requirements.txt` (потрібен `google-auth`), `./start_bot.sh restart`.
4. У логах має бути `Google Wallet: ready`. У мініапі — кнопка під Apple (онови картку в Telegram).

Якщо локально `WEBAPP_URL` — ngrok, логотип для API лишай `WALLET_LOGO_URL=https://craftcoffee.telebots.site/logo.png`.

### Операційні команди

```bash
./start_bot.sh start|restart|stop

# Пропущені чеки
python -m services.loyalty_cron --dry-run --days 7
python -m services.loyalty_cron --apply --days 7

# Poster tooling (не для продакшену)
python scripts/poster_tool.py
python scripts/test_order.py --list-spots
```

---

## Структура репозиторію

```
main.py                 # точка входу: polling + web
config.py               # env-конфіг
webapp_server.py        # Mini App + API + webhook
handlers/               # aiogram routers (client / admin)
services/               # Poster, loyalty, quests, referrals, wallet
database_functions/     # SQLite schema + access
webapp/                 # static Mini App
Content/                # тексти бота, локації
keyboards/ states/ utils/
scripts/                # ops / Poster test tools
KRAFT_LOYALTY/          # product decisions archive (optional)
```

Секрети, `database/data.db`, `cache/`, `logs/*.log`, сертифікати Wallet у git не зберігаються.
