"""Alert formatting, deduplication state, and notification dispatchers.

Supports:
- Console output (always human-readable)
- Telegram Bot API (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
- Discord Webhook (DISCORD_WEBHOOK_URL)
- macOS desktop notifications (osascript)
"""

import json
import os
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Set

from indicators import SignalResult


def load_env_file(env_path: str = ".env") -> None:
    """Minimal .env loader (does not override existing environment variables)."""
    path = Path(env_path)
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def format_price(price: float, market: str, symbol: str) -> str:
    if market == "forex":
        decimals = 3 if "JPY" in symbol.upper() else 5
        return f"{price:.{decimals}f}"
    if price >= 1000:
        return f"{price:,.2f}"
    if price >= 1:
        return f"{price:.4f}"
    return f"{price:.6f}"


def format_ts_utc(epoch_sec: int) -> str:
    return datetime.fromtimestamp(epoch_sec, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def format_alert(res: SignalResult) -> str:
    if res.signal_type == "ENTRY_LONG":
        badge = "🟢 LONG ENTRY"
    elif res.signal_type == "WARNING_PREPARE_LONG":
        badge = "🟡 WARNING: PREPARE LONG"
    elif res.signal_type == "ENTRY_SHORT":
        badge = "🔴 SHORT ENTRY"
    elif res.signal_type == "WARNING_PREPARE_SHORT":
        badge = "🟠 WARNING: PREPARE SHORT"
    else:
        badge = f"ℹ️ {res.trend}"

    price_s = format_price(res.close, res.market, res.symbol)
    e89_s = format_price(res.ema_fast, res.market, res.symbol)
    e200_s = format_price(res.ema_mid, res.market, res.symbol)
    e633_s = format_price(res.ema_slow, res.market, res.symbol)

    return (
        f"{badge} | {res.symbol} [{res.timeframe.upper()}]\n"
        f"Trend: {res.trend} (EMA 89={e89_s} | 200={e200_s} | 633={e633_s})\n"
        f"Close: {price_s}\n"
        f"Stoch(14,3,3): %K {res.prev_k:.2f} -> {res.curr_k:.2f} | %D {res.curr_d:.2f}\n"
        f"Candle: {format_ts_utc(res.candle_time)}\n"
        f"Note: {res.message}"
    )


class AlertState:
    """Persists sent alert keys in a JSON file to prevent duplicate notifications."""

    def __init__(self, state_path: str):
        self.path = Path(state_path)
        self._sent: Set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            self._sent = set()
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self._sent = set(str(x) for x in data)
            elif isinstance(data, dict) and isinstance(data.get("sent"), list):
                self._sent = set(str(x) for x in data["sent"])
        except Exception:
            self._sent = set()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Keep the last 5000 keys so the file stays compact
        items = sorted(self._sent)[-5000:]
        self.path.write_text(json.dumps({"sent": items}, indent=2), encoding="utf-8")

    @staticmethod
    def make_key(res: SignalResult) -> str:
        return f"{res.symbol}|{res.timeframe}|{res.candle_time}|{res.signal_type}"

    def has_sent(self, res: SignalResult) -> bool:
        return self.make_key(res) in self._sent

    def mark_sent(self, res: SignalResult) -> None:
        self._sent.add(self.make_key(res))

    def reset(self) -> None:
        self._sent.clear()
        if self.path.exists():
            self.path.unlink()


def send_telegram(text: str, timeout: int = 15) -> bool:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return 200 <= resp.status < 300


def send_discord(text: str, timeout: int = 15) -> bool:
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        return False
    payload = json.dumps({"content": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "EMAStochAlertBot/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return 200 <= resp.status < 300


def send_macos_notification(title: str, body: str) -> bool:
    safe_title = title.replace('"', '\\"')
    safe_body = body.replace("\n", " | ").replace('"', '\\"')
    script = f'display notification "{safe_body}" with title "{safe_title}"'
    try:
        subprocess.run(["osascript", "-e", script], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def dispatch_alert(res: SignalResult, notif_cfg: Dict) -> None:
    text = format_alert(res)
    if notif_cfg.get("console", True):
        print("\n" + "=" * 68)
        print(text)
        print("=" * 68)

    if notif_cfg.get("macos", False):
        title = f"{res.signal_type}: {res.symbol} ({res.timeframe})"
        send_macos_notification(title, res.message)

    if notif_cfg.get("telegram", True):
        try:
            send_telegram(text)
        except Exception as exc:
            print(f"[WARN] Telegram delivery failed: {exc}")

    if notif_cfg.get("discord", True):
        try:
            send_discord(text)
        except Exception as exc:
            print(f"[WARN] Discord delivery failed: {exc}")
