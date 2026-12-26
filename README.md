# EMA 89/200/633 + Stochastic (14,3,3) Alert Bot

Monitors **major crypto coins** and the **7 major forex pairs** on the **4H** and **1D** timeframes.

## Strategy Logic

1. **Trend Filter (EMA 89 / 200 / 633)**
   - `UPTREND`: `EMA 89 > EMA 200 > EMA 633` (configurable via `ema.require_strict_stack` in `config.json`)
   - `DOWNTREND`: `EMA 89 < EMA 200 < EMA 633`
   - `NEUTRAL`: mixed EMA alignment
2. **Long Entry Signals (only in `UPTREND`)**
   - `WARNING_PREPARE_LONG`: Slow Stochastic `(14, 3, 3)` `%K` dips **below 20** (`prev_k >= 20` and `curr_k < 20`).
   - `ENTRY_LONG`: Slow Stochastic `(14, 3, 3)` `%K` crosses **back above 20** (`prev_k <= 20` and `curr_k > 20`).
3. **Short Entry Signals (only in `DOWNTREND`)**
   - `WARNING_PREPARE_SHORT`: Slow Stochastic `(14, 3, 3)` `%K` rises **above 80** (`prev_k <= 80` and `curr_k > 80`).
   - `ENTRY_SHORT`: Slow Stochastic `(14, 3, 3)` `%K` crosses **back below 80** (`prev_k >= 80` and `curr_k < 80`).

By default, signals are evaluated on **closed candles only** to avoid mid-candle whipsaw alerts, and sent alert keys are saved to `state.json` so duplicates are never re-sent.

## Markets Covered

- **Crypto (Binance public API, Bybit fallback):** `BTC/USDT`, `ETH/USDT`, `SOL/USDT`, `BNB/USDT`, `XRP/USDT`, `ADA/USDT`, `AVAX/USDT`, `DOGE/USDT`, `LINK/USDT`, `DOT/USDT`
- **Forex Major 7 (Yahoo Finance API, resamples 1h -> 4h for EMA 633 warmup):** `EUR/USD`, `GBP/USD`, `USD/JPY`, `USD/CHF`, `AUD/USD`, `USD/CAD`, `NZD/USD`

No external Python packages or exchange API keys are required (pure Python 3.8+ standard library).

## Quick Start

```bash
cd /Users/kelvincheng/.gemini/antigravity/scratch/ema_stoch_alert_bot

# Print current trend + Stochastic table without sending alerts
python3 bot.py --status

# Run a single scan and trigger alerts
python3 bot.py --scan

# Filter by market or timeframe
python3 bot.py --scan --market forex --timeframe 4h
python3 bot.py --status --market crypto --timeframe 1d

# Run continuously (default every 15 minutes)
python3 bot.py --watch

# Verify notification setup with sample WARNING and ENTRY alerts
python3 bot.py --test-alert

# Reset duplicate-alert history
python3 bot.py --reset-state
```

## Optional Notifications (Telegram / Discord / macOS)

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Fill in `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` and/or `DISCORD_WEBHOOK_URL`.
3. To enable macOS desktop notifications, set `"macos": true` under `notifications` in `config.json`.
