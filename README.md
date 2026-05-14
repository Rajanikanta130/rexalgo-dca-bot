# RexAlgo DCA Trading Bot
**By Mudrex Product Team**

This is the live automation bot designed specifically to integrate with the RexAlgo platform. It executes a high-yield DCA (Dollar Cost Averaging) strategy powered by a robust 4H EMA Trend Filter and 5m RSI entries.

## 🚀 Features
- **Multi-Asset Support**: Trades `BTCUSDT` and `ETHUSDT` simultaneously.
- **RexAlgo Webhooks**: Automatically fires `MARKET open` and `LIMIT close` JSON payloads to the configured RexAlgo endpoint.
- **State Management**: Maintains local state (`bot_state.json`) to persist entry prices, safety order counts, and trade status across server restarts.
- **Bailout Protocol**: Prevents "bag holding" by automatically forcing a market exit if the 4H price closes below the 200 EMA macro-trend.

## ⚙️ Deployment Instructions (For Admin)

### 1. Requirements
- Python 3.8+
- The dependencies listed in `requirements.txt`.

```bash
pip install -r requirements.txt
```

### 2. Environment Variables
This bot requires a `.env` file to be present in the root directory for security reasons. Please copy `.env.example` to `.env` and insert the secret Webhook URL.

```bash
cp .env.example .env
# Edit .env and set REXALGO_WEBHOOK_URL
```

### 3. Running the Bot
You can run the bot in the background using `nohup`, `pm2`, or `systemd`.

```bash
python3 live_bot.py
```

The bot checks the Bybit data and evaluating conditions every 5 minutes (300 seconds).


