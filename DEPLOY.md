# 24/7 Cloud Deployment Guide (No Mac Needed)

Because this bot uses pure Python standard library with zero external dependencies, you can run it 24/7 for free.

## Option 1: GitHub Actions (Recommended — Free & Zero Server Maintenance)

Since you trade **4H and 1D** timeframes, GitHub Actions runs automatically 5 minutes after every 4H candle close UTC (`00:05, 04:05, 08:05, 12:05, 16:05, 20:05 UTC` — which also covers the `1D` close).

### Setup Steps
1. Create a **private** GitHub repository (e.g., `ema-stoch-alert-bot`).
2. Push this folder to GitHub:
   ```bash
   cd /Users/kelvincheng/.gemini/antigravity/scratch/ema_stoch_alert_bot
   git init
   git add .
   git commit -m "Initial commit: EMA 89/200/633 + Stoch(14,3,3) alert bot"
   git branch -M main
   git remote add origin https://github.com/<YOUR_USERNAME>/ema-stoch-alert-bot.git
   git push -u origin main
   ```
3. Add your notification secrets in GitHub:
   - Go to **Repo Settings -> Secrets and variables -> Actions -> New repository secret**
   - Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (from `@BotFather` + your chat ID)
   - And/or add `DISCORD_WEBHOOK_URL`
4. Verify workflow permissions:
   - Go to **Repo Settings -> Actions -> General -> Workflow permissions**
   - Ensure **Read and write permissions** is selected so the bot can persist `state.json` (prevents duplicate alerts).
5. Test immediately:
   - Go to the **Actions** tab -> **EMA Stoch 24/7 Alert Bot** -> **Run workflow**.

> **Note:** GitHub Actions cron runs slightly jittered (typically within 1–5 minutes), which is ideal for 4H and 1D closed-candle alerts.

## Option 2: Always-On Container (Railway / Render / Fly.io)

If you prefer a continuously running `--watch` container (e.g., with a shorter poll interval):
1. Connect the same GitHub repository to Railway, Render (Background Worker), or Fly.io.
2. It will detect the included `Dockerfile` automatically.
3. Set environment variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and/or `DISCORD_WEBHOOK_URL`.
4. To avoid losing `state.json` on container restarts, mount a persistent volume at `/app/data` and update `"state_file": "/app/data/state.json"` in `config.json`.
