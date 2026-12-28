"""Market data fetchers for crypto majors and forex major 7 pairs.

Uses zero third-party dependencies (standard library urllib):
- Crypto: Binance public REST API (/api/v3/klines) with Bybit v5 fallback.
- Forex:  Yahoo Finance public chart API (/v8/finance/chart) with 1h -> 4h resampling
          so EMA 633 has enough historical bars on both 4h and 1d timeframes.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional

from indicators import Candle

USER_AGENT = "Mozilla/5.0 (compatible; EMAStochAlertBot/1.0)"

TIMEFRAME_SECONDS = {
    "1h": 3600,
    "4h": 4 * 3600,
    "1d": 24 * 3600,
}

BYBIT_INTERVAL_MAP = {
    "4h": "240",
    "1d": "D",
}


def _http_get_json(url: str, timeout: int = 20) -> object:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw)


def _crypto_pair_to_exchange(symbol: str) -> str:
    return symbol.replace("/", "").replace("-", "").upper()


def _forex_pair_to_yahoo(symbol: str) -> str:
    clean = symbol.replace("/", "").replace("-", "").upper()
    if clean.endswith("=X"):
        return clean
    return f"{clean}=X"


def _fetch_binance_host(
    host: str,
    symbol: str,
    timeframe: str,
    limit: int = 1200,
    timeout: int = 20,
) -> List[Candle]:
    """Fetch paginated klines from a Binance public REST host (no API key needed)."""
    pair = _crypto_pair_to_exchange(symbol)
    tf_sec = TIMEFRAME_SECONDS[timeframe]
    now_ms = int(time.time() * 1000)

    all_rows: List[list] = []
    end_time: Optional[int] = None
    remaining = limit

    while remaining > 0:
        batch = min(remaining, 1000)
        params = {
            "symbol": pair,
            "interval": timeframe,
            "limit": str(batch),
        }
        if end_time is not None:
            params["endTime"] = str(end_time)
        url = f"https://{host}/api/v3/klines?{urllib.parse.urlencode(params)}"
        data = _http_get_json(url, timeout=timeout)
        if not isinstance(data, list) or not data:
            break
        all_rows = data + all_rows
        oldest_open_ms = int(data[0][0])
        end_time = oldest_open_ms - 1
        remaining -= len(data)
        if len(data) < batch:
            break

    # Deduplicate by open time and sort ascending
    by_ts: Dict[int, Candle] = {}
    for row in all_rows:
        open_ms = int(row[0])
        close_ms = int(row[6])
        open_sec = open_ms // 1000
        is_closed = close_ms <= now_ms
        by_ts[open_sec] = Candle(
            timestamp=open_sec,
            open=float(row[1]),
            high=float(row[2]),
            low=float(row[3]),
            close=float(row[4]),
            volume=float(row[5]),
            is_closed=is_closed,
        )

    candles = [by_ts[ts] for ts in sorted(by_ts.keys())]
    # Double-check last candle close status
    if candles:
        last = candles[-1]
        if (last.timestamp + tf_sec) > int(time.time()):
            last.is_closed = False
    return candles


def fetch_binance_vision_klines(
    symbol: str,
    timeframe: str,
    limit: int = 1200,
    timeout: int = 20,
) -> List[Candle]:
    """Binance official public market-data mirror (works from US cloud runners)."""
    return _fetch_binance_host("data-api.binance.vision", symbol, timeframe, limit=limit, timeout=timeout)


def fetch_binance_klines(
    symbol: str,
    timeframe: str,
    limit: int = 1200,
    timeout: int = 20,
) -> List[Candle]:
    """Fetch paginated klines from Binance public API (no API key needed)."""
    return _fetch_binance_host("api.binance.com", symbol, timeframe, limit=limit, timeout=timeout)


def fetch_bybit_klines(
    symbol: str,
    timeframe: str,
    limit: int = 1200,
    timeout: int = 20,
) -> List[Candle]:
    """Fallback crypto fetcher using Bybit public v5 klines API."""
    pair = _crypto_pair_to_exchange(symbol)
    interval = BYBIT_INTERVAL_MAP[timeframe]
    tf_sec = TIMEFRAME_SECONDS[timeframe]
    now_sec = int(time.time())

    by_ts: Dict[int, Candle] = {}
    end_ms: Optional[int] = None
    remaining = limit

    while remaining > 0:
        batch = min(remaining, 1000)
        params = {
            "category": "spot",
            "symbol": pair,
            "interval": interval,
            "limit": str(batch),
        }
        if end_ms is not None:
            params["end"] = str(end_ms)
        url = f"https://api.bybit.com/v5/market/kline?{urllib.parse.urlencode(params)}"
        payload = _http_get_json(url, timeout=timeout)
        if not isinstance(payload, dict):
            break
        rows = payload.get("result", {}).get("list", [])
        if not rows:
            break
        # Bybit returns newest first
        oldest_ms = int(rows[-1][0])
        for row in rows:
            open_sec = int(row[0]) // 1000
            is_closed = (open_sec + tf_sec) <= now_sec
            by_ts[open_sec] = Candle(
                timestamp=open_sec,
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                is_closed=is_closed,
            )
        end_ms = oldest_ms - 1
        remaining -= len(rows)
        if len(rows) < batch:
            break

    return [by_ts[ts] for ts in sorted(by_ts.keys())]


def fetch_crypto_candles(
    symbol: str,
    timeframe: str,
    limit: int = 1200,
    timeout: int = 20,
) -> List[Candle]:
    """Fetch crypto candles from Binance Vision (US-safe), Binance, or Bybit."""
    errors = []
    for name, fn in (
        ("BinanceVision", fetch_binance_vision_klines),
        ("Binance", fetch_binance_klines),
        ("Bybit", fetch_bybit_klines),
    ):
        try:
            candles = fn(symbol, timeframe, limit=limit, timeout=timeout)
            if candles:
                return candles
            errors.append(f"{name}: empty response")
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise RuntimeError(f"Failed to fetch crypto {symbol} ({timeframe}): {'; '.join(errors)}")


def resample_candles(candles: List[Candle], bucket_seconds: int) -> List[Candle]:
    """Resample lower-timeframe candles (e.g., 1h) into UTC-aligned higher-timeframe buckets (e.g., 4h)."""
    if not candles:
        return []

    buckets: Dict[int, List[Candle]] = {}
    for c in sorted(candles, key=lambda x: x.timestamp):
        bucket_ts = (c.timestamp // bucket_seconds) * bucket_seconds
        buckets.setdefault(bucket_ts, []).append(c)

    now_sec = int(time.time())
    out: List[Candle] = []
    for bts in sorted(buckets.keys()):
        group = buckets[bts]
        out.append(
            Candle(
                timestamp=bts,
                open=group[0].open,
                high=max(g.high for g in group),
                low=min(g.low for g in group),
                close=group[-1].close,
                volume=sum(g.volume for g in group),
                is_closed=(bts + bucket_seconds) <= now_sec,
            )
        )
    return out


def fetch_yahoo_candles(
    yahoo_symbol: str,
    interval: str,
    range_str: str,
    timeout: int = 20,
) -> List[Candle]:
    """Fetch OHLCV candles from Yahoo Finance public chart API."""
    params = {
        "interval": interval,
        "range": range_str,
        "includePrePost": "false",
    }
    encoded_sym = urllib.parse.quote(yahoo_symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded_sym}?{urllib.parse.urlencode(params)}"
    payload = _http_get_json(url, timeout=timeout)
    if not isinstance(payload, dict):
        raise ValueError("Invalid Yahoo Finance response format")

    chart = payload.get("chart", {})
    err = chart.get("error")
    if err:
        raise RuntimeError(f"Yahoo Finance error: {err}")

    results = chart.get("result") or []
    if not results:
        return []

    result = results[0]
    timestamps = result.get("timestamp") or []
    indicators = result.get("indicators", {})
    quotes = indicators.get("quote") or []
    if not timestamps or not quotes:
        return []

    q = quotes[0]
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    volumes = q.get("volume") or []

    now_sec = int(time.time())
    tf_sec = TIMEFRAME_SECONDS.get(interval, 3600)

    candles: List[Candle] = []
    for i, ts in enumerate(timestamps):
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        l = lows[i] if i < len(lows) else None
        c = closes[i] if i < len(closes) else None
        v = volumes[i] if i < len(volumes) else 0
        if o is None or h is None or l is None or c is None:
            continue
        open_sec = int(ts)
        candles.append(
            Candle(
                timestamp=open_sec,
                open=float(o),
                high=float(h),
                low=float(l),
                close=float(c),
                volume=float(v or 0.0),
                is_closed=(open_sec + tf_sec) <= now_sec,
            )
        )
    return candles


def fetch_forex_candles(
    symbol: str,
    timeframe: str,
    daily_range: str = "5y",
    intraday_source_range: str = "730d",
    timeout: int = 20,
) -> List[Candle]:
    """Fetch forex candles via Yahoo Finance (resamples 1h -> 4h for EMA 633 warmup)."""
    yahoo_sym = _forex_pair_to_yahoo(symbol)
    if timeframe == "1d":
        return fetch_yahoo_candles(yahoo_sym, interval="1d", range_str=daily_range, timeout=timeout)
    if timeframe == "4h":
        hourly = fetch_yahoo_candles(
            yahoo_sym,
            interval="1h",
            range_str=intraday_source_range,
            timeout=timeout,
        )
        return resample_candles(hourly, TIMEFRAME_SECONDS["4h"])
    raise ValueError(f"Unsupported forex timeframe: {timeframe}")
