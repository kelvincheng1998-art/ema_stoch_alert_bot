#!/usr/bin/env python3
"""EMA 89/200/633 + Stochastic (14,3,3) Long & Short Entry Alert Bot.

Monitors major crypto coins and the 7 major forex pairs on 4h and 1d timeframes:
1. Identifies trend via EMA 89 / 200 / 633.
2. In UPTREND:
   - WARNING_PREPARE_LONG when Stochastic(14,3,3) %K dips below 20.
   - ENTRY_LONG when Stochastic(14,3,3) %K crosses back above 20.
3. In DOWNTREND:
   - WARNING_PREPARE_SHORT when Stochastic(14,3,3) %K rises above 80.
   - ENTRY_SHORT when Stochastic(14,3,3) %K crosses back below 80.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

from data_fetcher import fetch_crypto_candles, fetch_forex_candles
from indicators import SignalResult, evaluate_symbol
from notifier import (
    AlertState,
    dispatch_alert,
    format_price,
    format_ts_utc,
    load_env_file,
)

BASE_DIR = Path(__file__).resolve().parent


def load_config(config_path: str) -> Dict:
    path = Path(config_path)
    if not path.is_absolute():
        path = BASE_DIR / path
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def print_status_table(results: List[SignalResult]) -> None:
    if not results:
        print("No data results to display.")
        return

    header = (
        f"{'SYMBOL':<10} {'MKT':<6} {'TF':<4} {'TREND':<10} "
        f"{'CLOSE':>12} {'STO%K':>7} {'STO%D':>7} {'SIGNAL':<22} {'CANDLE (UTC)'}"
    )
    print("\n" + header)
    print("-" * len(header))
    for r in results:
        sig = r.signal_type or "-"
        price_s = format_price(r.close, r.market, r.symbol)
        print(
            f"{r.symbol:<10} {r.market:<6} {r.timeframe:<4} {r.trend:<10} "
            f"{price_s:>12} {r.curr_k:>7.2f} {r.curr_d:>7.2f} {sig:<22} {format_ts_utc(r.candle_time)}"
        )
    print("-" * len(header))


def collect_targets(cfg: Dict, market_filter: str) -> List[Tuple[str, str]]:
    targets: List[Tuple[str, str]] = []
    if market_filter in ("all", "crypto"):
        for sym in cfg.get("crypto_symbols", []):
            targets.append(("crypto", sym))
    if market_filter in ("all", "forex"):
        for sym in cfg.get("forex_symbols", []):
            targets.append(("forex", sym))
    return targets


def run_scan(
    cfg: Dict,
    state: AlertState,
    market_filter: str = "all",
    tf_filter: str = "all",
    include_open: bool = False,
    send_alerts: bool = True,
) -> Tuple[List[SignalResult], List[SignalResult], List[str]]:
    data_cfg = cfg.get("data", {})
    bot_cfg = cfg.get("bot", {})
    notif_cfg = cfg.get("notifications", {})

    timeout = int(data_cfg.get("request_timeout_sec", 20))
    delay = float(data_cfg.get("rate_limit_delay_sec", 0.25))
    crypto_bars = int(data_cfg.get("crypto_bars", 1200))
    fx_daily_range = str(data_cfg.get("forex_1d_range", "5y"))
    fx_intraday_range = str(data_cfg.get("forex_4h_source_range", "730d"))

    use_closed = False if include_open else bool(bot_cfg.get("use_closed_candles_only", True))
    timeframes = cfg.get("timeframes", ["4h", "1d"])
    if tf_filter != "all":
        timeframes = [tf for tf in timeframes if tf == tf_filter]

    targets = collect_targets(cfg, market_filter)
    results: List[SignalResult] = []
    triggered: List[SignalResult] = []
    errors: List[str] = []

    for market, symbol in targets:
        for tf in timeframes:
            try:
                if market == "crypto":
                    candles = fetch_crypto_candles(symbol, tf, limit=crypto_bars, timeout=timeout)
                else:
                    candles = fetch_forex_candles(
                        symbol,
                        tf,
                        daily_range=fx_daily_range,
                        intraday_source_range=fx_intraday_range,
                        timeout=timeout,
                    )

                res = evaluate_symbol(
                    symbol=symbol,
                    market=market,
                    timeframe=tf,
                    candles=candles,
                    config=cfg,
                    use_closed_candles_only=use_closed,
                )
                if res is None:
                    errors.append(f"{symbol} [{tf}]: insufficient bars for EMA {cfg['ema']['slow']}")
                else:
                    results.append(res)
                    if res.signal_type:
                        triggered.append(res)
                        if send_alerts and not state.has_sent(res):
                            dispatch_alert(res, notif_cfg)
                            state.mark_sent(res)
            except Exception as exc:
                errors.append(f"{symbol} [{tf}]: {exc}")

            if delay > 0:
                time.sleep(delay)

    if send_alerts:
        state.save()

    return results, triggered, errors


def send_test_alerts(cfg: Dict) -> None:
    notif_cfg = cfg.get("notifications", {})
    now_sec = int(time.time())
    sample_warn = SignalResult(
        symbol="BTC/USDT",
        market="crypto",
        timeframe="4h",
        candle_time=now_sec,
        close=95200.00,
        ema_fast=94100.00,
        ema_mid=91500.00,
        ema_slow=82400.00,
        trend="UPTREND",
        prev_k=22.40,
        curr_k=18.15,
        curr_d=21.10,
        signal_type="WARNING_PREPARE_LONG",
        message="TEST ALERT — Stoch(14,3,3) %K dipped below 20 in EMA 89/200/633 UPTREND.",
    )
    sample_entry = SignalResult(
        symbol="EUR/USD",
        market="forex",
        timeframe="1d",
        candle_time=now_sec,
        close=1.08450,
        ema_fast=1.07820,
        ema_mid=1.07110,
        ema_slow=1.06230,
        trend="UPTREND",
        prev_k=18.90,
        curr_k=22.65,
        curr_d=19.80,
        signal_type="ENTRY_LONG",
        message="TEST ALERT — Stoch(14,3,3) %K crossed back above 20 in EMA 89/200/633 UPTREND.",
    )
    sample_short_warn = SignalResult(
        symbol="SOL/USDT",
        market="crypto",
        timeframe="4h",
        candle_time=now_sec,
        close=142.50,
        ema_fast=148.20,
        ema_mid=155.80,
        ema_slow=168.40,
        trend="DOWNTREND",
        prev_k=78.10,
        curr_k=83.45,
        curr_d=79.30,
        signal_type="WARNING_PREPARE_SHORT",
        message="TEST ALERT — Stoch(14,3,3) %K rose above 80 in EMA 89/200/633 DOWNTREND.",
    )
    sample_short_entry = SignalResult(
        symbol="GBP/USD",
        market="forex",
        timeframe="1d",
        candle_time=now_sec,
        close=1.24120,
        ema_fast=1.25300,
        ema_mid=1.26450,
        ema_slow=1.27880,
        trend="DOWNTREND",
        prev_k=81.60,
        curr_k=76.90,
        curr_d=80.10,
        signal_type="ENTRY_SHORT",
        message="TEST ALERT — Stoch(14,3,3) %K crossed back below 80 in EMA 89/200/633 DOWNTREND.",
    )
    dispatch_alert(sample_warn, notif_cfg)
    dispatch_alert(sample_entry, notif_cfg)
    dispatch_alert(sample_short_warn, notif_cfg)
    dispatch_alert(sample_short_entry, notif_cfg)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="EMA 89/200/633 + Stochastic (14,3,3) Long Entry Alert Bot"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scan", action="store_true", help="Run a single scan and send new alerts (default).")
    mode.add_argument("--status", action="store_true", help="Print trend/stochastic table without sending alerts.")
    mode.add_argument("--watch", action="store_true", help="Run continuously on poll_interval_sec.")
    mode.add_argument("--test-alert", action="store_true", help="Send sample WARNING and ENTRY alerts.")
    mode.add_argument("--reset-state", action="store_true", help="Clear saved alert deduplication history.")

    parser.add_argument("--config", default="config.json", help="Path to config JSON file.")
    parser.add_argument("--market", choices=["all", "crypto", "forex"], default="all", help="Filter market.")
    parser.add_argument("--timeframe", choices=["all", "4h", "1d"], default="all", help="Filter timeframe.")
    parser.add_argument("--include-open", action="store_true", help="Evaluate live unclosed candles too.")
    return parser.parse_args()


def main() -> int:
    load_env_file(str(BASE_DIR / ".env"))
    args = parse_args()
    cfg = load_config(args.config)

    state_file = Path(cfg.get("bot", {}).get("state_file", "state.json"))
    if not state_file.is_absolute():
        state_file = BASE_DIR / state_file
    state = AlertState(str(state_file))

    if args.reset_state:
        state.reset()
        print(f"Cleared alert state at {state_file}")
        return 0

    if args.test_alert:
        send_test_alerts(cfg)
        return 0

    def execute_once(send_alerts: bool) -> None:
        stamp = format_ts_utc(int(time.time()))
        print(f"[{stamp}] Scanning market={args.market}, timeframe={args.timeframe}...")
        results, triggered, errors = run_scan(
            cfg=cfg,
            state=state,
            market_filter=args.market,
            tf_filter=args.timeframe,
            include_open=args.include_open,
            send_alerts=send_alerts,
        )
        print_status_table(results)
        print(f"Summary: {len(results)} evaluated | {len(triggered)} active signals | {len(errors)} errors")
        if errors:
            print("Errors:")
            for err in errors:
                print(f"  - {err}")

    if args.status:
        execute_once(send_alerts=False)
        return 0

    if args.watch:
        interval = int(cfg.get("bot", {}).get("poll_interval_sec", 900))
        print(f"Watch mode started. Polling every {interval}s. Press Ctrl+C to stop.")
        try:
            while True:
                execute_once(send_alerts=True)
                time.sleep(interval)
        except KeyboardInterrupt:
            print("\nStopped.")
            return 0

    execute_once(send_alerts=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
