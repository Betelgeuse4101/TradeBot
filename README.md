# TradeBot

TradeBot is a Telegram bot for tracking a manually entered investment portfolio, looking up Moscow Exchange prices, and receiving one-time alerts for price or percentage thresholds.

Built with Python, aiogram, PostgreSQL, asyncpg, and the Moscow Exchange ISS API.

## What it looks like

![Illustrative workflow with fictional prices: add two shares at ₽100 each, see a ₽240 portfolio value and a ₽40 gain, and receive an alert when the quote reaches ₽120.](docs/demo.svg)

The illustration uses fictional prices. The bot's Telegram buttons are in Russian.

## How it works

- **Telegram dialogs.** [Handlers](handlers/) guide the user through entering positions and thresholds. [Dialog state](database/fsm_storage.py) is stored in PostgreSQL so each step can retrieve the inputs from earlier messages.
- **Quote retrieval.** The [MOEX client](moex_client.py) handles API requests and rate limiting. The [price service](services/price_service.py) uses cached and stored quotes and refreshes tracked symbols in the background.
- **Valuation.** The [portfolio service](services/portfolio_service.py) uses typed quote and valuation records for both the Telegram screens and alert checks. Quotes carry an observation time and freshness. A database quote and a saved position price take precedence over purchase cost, in that order. Mixed-currency portfolios show separate totals per currency. Portfolio-wide alerts require positions in one currency, and alert checks require market prices.
- **Alert delivery.** The [alert worker](services/alert_service.py) records the value that triggered an alert in PostgreSQL, then takes a time-limited claim before sending. A failed send can be retried after a restart. Confirmed deliveries leave the active list. If Telegram accepts a message and the worker loses the acknowledgement before saving it, a retry can send a duplicate.

## Run locally

You need Python 3.12 (the CI target), a test bot token from [@BotFather](https://t.me/BotFather), and a running PostgreSQL server. Create an empty database named `moex_bot` owned by a local login for this project. Startup runs [versioned database migrations](database/migrations/) before processing updates. Running the bot requires access to Telegram and MOEX ISS.

```bash
git clone https://github.com/Betelgeuse4101/TradeBot.git
cd TradeBot
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows, run these commands from the cloned repository in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `BOT_TOKEN`, `DB_USER`, and `DB_PASSWORD` in your local `.env`. Adjust `DB_HOST`, `DB_PORT`, and `DB_NAME` if your setup differs. Start the bot with `python main.py` on macOS or Linux, or `.\.venv\Scripts\python.exe main.py` in PowerShell.

### Try the Telegram flow

1. Send `/start` to your test bot and select **Создать портфель** (Create portfolio). Name it `Demo`, then enter a description or select **Пропустить** (Skip).
2. Select **Добавить актив** (Add asset), enter a supported MOEX ticker such as `SBER`, and enter a quantity of `2`. Choose a purchase price and confirm.
3. Open **Статистика** (Statistics) to see the portfolio value, purchase cost, and gain or loss. The actual values depend on the quote returned by ISS.
4. Select **Назад** (Back) to return to the portfolio. Open **Список активов** (Asset list), choose the position, and select **Уведомление** (Alert). Set an upward price threshold above the displayed quote. A Telegram message should arrive after a background check sees a quote at or above the threshold.

The public [MOEX ISS feed](https://www.moex.com/a8531) may provide delayed data. The freshness indicator reflects when TradeBot fetched the quote. See the [MOEX market data policy](https://www.moex.com/en/datapolicy/) before redistributing market data.

### Upgrade an existing database

Stop the existing bot and take a PostgreSQL backup before upgrading. Start the new version with the same database configuration. Startup adopts the legacy tables and applies the alert delivery migration in a transaction. If a rollback is needed, stop the new bot and restore the pre-upgrade backup before starting the previous code. A restore returns the database to the backup point.

## Run tests

```bash
python -m unittest discover -s tests -v
```

In PowerShell, use `.\.venv\Scripts\python.exe` in place of `python`. To include the PostgreSQL tests, set `TRADEBOT_TEST_POSTGRES_DSN` to a disposable database whose login can create schemas, then run the same command. Those tests exercise fresh and legacy migrations, concurrent workers, and the complete Telegram handler flow with fictional quotes and a simulated Telegram connection. A test bot token is only needed for the manual Telegram check above.
