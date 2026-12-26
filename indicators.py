"""Pure-Python indicator math matching TradingView formulas.

Provides:
- EMA (89 / 200 / 633)
- Slow Stochastic (14, 3, 3) -> %K and %D
- Trend classification
- Long setup alert detection (warning dip below 20, entry cross back above 20)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass
class Candle:
    timestamp: int  # Unix epoch seconds (candle open time, UTC)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    is_closed: bool = True


@dataclass
class SignalResult:
    symbol: str
    market: str  # "crypto" or "forex"
    timeframe: str  # "4h" or "1d"
    candle_time: int
    close: float
    ema_fast: float
    ema_mid: float
    ema_slow: float
    trend: str  # "UPTREND", "DOWNTREND", "NEUTRAL"
    prev_k: float
    curr_k: float
    curr_d: float
    signal_type: Optional[str] = None  # WARNING_PREPARE_LONG | ENTRY_LONG | WARNING_PREPARE_SHORT | ENTRY_SHORT | None
    message: str = ""


def sma(values: List[Optional[float]], period: int) -> List[Optional[float]]:
    """Simple moving average preserving None placeholders."""
    if period <= 0:
        raise ValueError("SMA period must be > 0")
    out: List[Optional[float]] = [None] * len(values)
    for i in range(len(values)):
        if i + 1 < period:
            continue
        window = values[i - period + 1 : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = sum(v for v in window if v is not None) / period
    return out


def ema(values: List[float], period: int) -> List[Optional[float]]:
    """Exponential moving average matching TradingView ta.ema.

    Seeds with the SMA of the first `period` values, then applies:
        ema[i] = alpha * value[i] + (1 - alpha) * ema[i - 1]
    where alpha = 2 / (period + 1).
    """
    if period <= 0:
        raise ValueError("EMA period must be > 0")
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if n < period:
        return out

    alpha = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, n):
        curr = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = curr
        prev = curr
    return out


def stochastic(
    highs: List[float],
    lows: List[float],
    closes: List[float],
    k_period: int = 14,
    k_smooth: int = 3,
    d_smooth: int = 3,
) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """Slow Stochastic Oscillator matching TradingView (14, 3, 3).

    raw_k = 100 * (close - lowest_low(k_period)) / (highest_high(k_period) - lowest_low(k_period))
    %K    = SMA(raw_k, k_smooth)
    %D    = SMA(%K, d_smooth)
    """
    n = len(closes)
    if not (len(highs) == n and len(lows) == n):
        raise ValueError("highs, lows, and closes must have equal length")

    raw_k: List[Optional[float]] = [None] * n
    for i in range(k_period - 1, n):
        hh = max(highs[i - k_period + 1 : i + 1])
        ll = min(lows[i - k_period + 1 : i + 1])
        denom = hh - ll
        if denom == 0:
            raw_k[i] = 50.0 if (i == 0 or raw_k[i - 1] is None) else raw_k[i - 1]
        else:
            raw_k[i] = 100.0 * (closes[i] - ll) / denom

    slow_k = sma(raw_k, k_smooth)
    slow_d = sma(slow_k, d_smooth)
    return slow_k, slow_d


def classify_trend(
    close: float,
    ema_fast: float,
    ema_mid: float,
    ema_slow: float,
    require_strict_stack: bool = True,
) -> str:
    """Classify trend using EMA 89 / 200 / 633.

    Strict stack (default):
        UPTREND   -> EMA 89 > EMA 200 > EMA 633
        DOWNTREND -> EMA 89 < EMA 200 < EMA 633
        NEUTRAL   -> anything else

    Relaxed mode (require_strict_stack=False):
        UPTREND   -> Close > EMA 633 and EMA 89 > EMA 200
        DOWNTREND -> Close < EMA 633 and EMA 89 < EMA 200
        NEUTRAL   -> anything else
    """
    if require_strict_stack:
        if ema_fast > ema_mid > ema_slow:
            return "UPTREND"
        if ema_fast < ema_mid < ema_slow:
            return "DOWNTREND"
        return "NEUTRAL"

    if close > ema_slow and ema_fast > ema_mid:
        return "UPTREND"
    if close < ema_slow and ema_fast < ema_mid:
        return "DOWNTREND"
    return "NEUTRAL"


def evaluate_symbol(
    symbol: str,
    market: str,
    timeframe: str,
    candles: List[Candle],
    config: Dict,
    use_closed_candles_only: bool = True,
) -> Optional[SignalResult]:
    """Compute EMA 89/200/633 trend and Stochastic (14,3,3) long entry signals."""
    filtered = [c for c in candles if c.is_closed] if use_closed_candles_only else list(candles)
    ema_cfg = config.get("ema", {})
    stoch_cfg = config.get("stochastic", {})
    bot_cfg = config.get("bot", {})

    fast_p = int(ema_cfg.get("fast", 89))
    mid_p = int(ema_cfg.get("mid", 200))
    slow_p = int(ema_cfg.get("slow", 633))
    strict_stack = bool(ema_cfg.get("require_strict_stack", True))

    k_period = int(stoch_cfg.get("k_period", 14))
    k_smooth = int(stoch_cfg.get("k_smooth", 3))
    d_smooth = int(stoch_cfg.get("d_smooth", 3))
    oversold = float(stoch_cfg.get("oversold_level", 20.0))
    overbought = float(stoch_cfg.get("overbought_level", 80.0))
    alert_ongoing_long = bool(bot_cfg.get("alert_on_ongoing_below_20", False))
    alert_ongoing_short = bool(bot_cfg.get("alert_on_ongoing_above_80", False))

    min_bars = max(slow_p, k_period + k_smooth + d_smooth) + 2
    if len(filtered) < min_bars:
        return None

    highs = [c.high for c in filtered]
    lows = [c.low for c in filtered]
    closes = [c.close for c in filtered]

    ema_f = ema(closes, fast_p)
    ema_m = ema(closes, mid_p)
    ema_s = ema(closes, slow_p)
    slow_k, slow_d = stochastic(highs, lows, closes, k_period, k_smooth, d_smooth)

    idx = len(filtered) - 1
    prev_idx = idx - 1

    if any(
        val is None
        for val in (
            ema_f[idx],
            ema_m[idx],
            ema_s[idx],
            slow_k[prev_idx],
            slow_k[idx],
            slow_d[idx],
        )
    ):
        return None

    curr_close = closes[idx]
    ef = float(ema_f[idx])  # type: ignore[arg-type]
    em = float(ema_m[idx])  # type: ignore[arg-type]
    es = float(ema_s[idx])  # type: ignore[arg-type]
    prev_k = float(slow_k[prev_idx])  # type: ignore[arg-type]
    curr_k = float(slow_k[idx])  # type: ignore[arg-type]
    curr_d = float(slow_d[idx])  # type: ignore[arg-type]

    trend = classify_trend(curr_close, ef, em, es, require_strict_stack=strict_stack)

    signal_type: Optional[str] = None
    message = ""

    if trend == "UPTREND":
        # Entry: Stoch %K crosses back ABOVE 20
        if prev_k <= oversold and curr_k > oversold:
            signal_type = "ENTRY_LONG"
            message = (
                f"LONG ENTRY: Stoch({k_period},{k_smooth},{d_smooth}) %K crossed back above "
                f"{oversold:.0f} ({prev_k:.2f} -> {curr_k:.2f}) in EMA {fast_p}/{mid_p}/{slow_p} UPTREND."
            )
        # Warning: Stoch %K dips BELOW 20
        elif (prev_k >= oversold and curr_k < oversold) or (alert_ongoing_long and curr_k < oversold):
            signal_type = "WARNING_PREPARE_LONG"
            message = (
                f"PREPARE FOR LONG: Stoch({k_period},{k_smooth},{d_smooth}) %K dipped below "
                f"{oversold:.0f} ({prev_k:.2f} -> {curr_k:.2f}) in EMA {fast_p}/{mid_p}/{slow_p} UPTREND."
            )
    elif trend == "DOWNTREND":
        # Entry: Stoch %K crosses back BELOW 80
        if prev_k >= overbought and curr_k < overbought:
            signal_type = "ENTRY_SHORT"
            message = (
                f"SHORT ENTRY: Stoch({k_period},{k_smooth},{d_smooth}) %K crossed back below "
                f"{overbought:.0f} ({prev_k:.2f} -> {curr_k:.2f}) in EMA {fast_p}/{mid_p}/{slow_p} DOWNTREND."
            )
        # Warning: Stoch %K rises ABOVE 80
        elif (prev_k <= overbought and curr_k > overbought) or (alert_ongoing_short and curr_k > overbought):
            signal_type = "WARNING_PREPARE_SHORT"
            message = (
                f"PREPARE FOR SHORT: Stoch({k_period},{k_smooth},{d_smooth}) %K rose above "
                f"{overbought:.0f} ({prev_k:.2f} -> {curr_k:.2f}) in EMA {fast_p}/{mid_p}/{slow_p} DOWNTREND."
            )

    return SignalResult(
        symbol=symbol,
        market=market,
        timeframe=timeframe,
        candle_time=filtered[idx].timestamp,
        close=curr_close,
        ema_fast=ef,
        ema_mid=em,
        ema_slow=es,
        trend=trend,
        prev_k=prev_k,
        curr_k=curr_k,
        curr_d=curr_d,
        signal_type=signal_type,
        message=message,
    )
