import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data_fetcher import resample_candles
from indicators import Candle, classify_trend, ema, evaluate_symbol, stochastic
from notifier import AlertState, format_alert


def make_test_config(strict_stack: bool = True, alert_ongoing: bool = False):
    return {
        "ema": {
            "fast": 20,
            "mid": 50,
            "slow": 100,
            "require_strict_stack": strict_stack,
        },
        "stochastic": {
            "k_period": 14,
            "k_smooth": 3,
            "d_smooth": 3,
            "oversold_level": 20.0,
            "overbought_level": 80.0,
        },
        "bot": {
            "use_closed_candles_only": True,
            "alert_on_ongoing_below_20": alert_ongoing,
        },
    }


def make_uptrend_candles(count: int = 80) -> list:
    # Steady upward slope so EMA fast > mid > slow
    candles = []
    base_ts = 1700000000
    for i in range(count):
        price = 100.0 + i * 1.5
        candles.append(
            Candle(
                timestamp=base_ts + i * 14400,
                open=price - 0.5,
                high=price + 1.0,
                low=price - 1.0,
                close=price,
                volume=1000.0,
                is_closed=True,
            )
        )
    return candles


def make_dip_then_rebound_candles() -> tuple:
    """Create an uptrend dataset that produces:
    - a WARNING_PREPARE_LONG frame where %K dips below 20
    - an ENTRY_LONG frame where %K crosses back above 20
    """
    candles = make_uptrend_candles(140)
    base_ts = candles[-1].timestamp + 14400
    last_price = candles[-1].close

    # Pull back enough to push slow %K below 20 while EMA 20 > 50 > 100 stays intact
    pullback_offsets = [-2.0, -3.5, -5.0, -6.5, -8.0, -9.0, -10.0, -11.0]
    for i, off in enumerate(pullback_offsets):
        p = last_price + off
        candles.append(
            Candle(
                timestamp=base_ts + i * 14400,
                open=p + 0.5,
                high=p + 1.0,
                low=p - 1.0,
                close=p,
                is_closed=True,
            )
        )

    warn_idx = None
    entry_idx = None
    cfg = make_test_config()

    for end in range(140, len(candles) + 1):
        res = evaluate_symbol("BTC/USDT", "crypto", "4h", candles[:end], cfg)
        if res and res.signal_type == "WARNING_PREPARE_LONG" and warn_idx is None:
            warn_idx = end
            break

    # Now rebound so %K crosses back above 20
    rebound_start_ts = candles[-1].timestamp + 14400
    rebound_base = candles[-1].close
    for i in range(1, 10):
        p = rebound_base + i * 2.5
        candles.append(
            Candle(
                timestamp=rebound_start_ts + i * 14400,
                open=p - 1.0,
                high=p + 1.0,
                low=p - 1.5,
                close=p,
                is_closed=True,
            )
        )

    for end in range(warn_idx or 140, len(candles) + 1):
        res = evaluate_symbol("BTC/USDT", "crypto", "4h", candles[:end], cfg)
        if res and res.signal_type == "ENTRY_LONG":
            entry_idx = end
            break

    return candles, warn_idx, entry_idx


class TestIndicatorsAndSignals(unittest.TestCase):
    def test_ema_seed_and_smoothing(self):
        vals = [10.0, 12.0, 14.0, 16.0, 18.0]
        res = ema(vals, 3)
        self.assertIsNone(res[0])
        self.assertIsNone(res[1])
        self.assertAlmostEqual(res[2], 12.0, places=6)
        # alpha = 2 / (3 + 1) = 0.5
        self.assertAlmostEqual(res[3], 0.5 * 16.0 + 0.5 * 12.0, places=6)
        self.assertAlmostEqual(res[4], 0.5 * 18.0 + 0.5 * 14.0, places=6)

    def test_stochastic_range_and_flat_market(self):
        # Strictly rising market should yield 100
        n = 25
        highs = [float(i + 2) for i in range(n)]
        lows = [float(i) for i in range(n)]
        closes = [float(i + 2) for i in range(n)]
        k, d = stochastic(highs, lows, closes, 14, 3, 3)
        self.assertAlmostEqual(k[-1], 100.0, places=6)
        self.assertAlmostEqual(d[-1], 100.0, places=6)

        # Flat market should not raise ZeroDivisionError
        flat = [50.0] * 25
        kf, df = stochastic(flat, flat, flat, 14, 3, 3)
        self.assertIsNotNone(kf[-1])
        self.assertIsNotNone(df[-1])

    def test_trend_classification(self):
        self.assertEqual(classify_trend(100, 95, 90, 80, True), "UPTREND")
        self.assertEqual(classify_trend(70, 75, 80, 90, True), "DOWNTREND")
        self.assertEqual(classify_trend(95, 92, 96, 85, True), "NEUTRAL")
        self.assertEqual(classify_trend(95, 92, 90, 85, False), "UPTREND")
        self.assertEqual(classify_trend(70, 80, 85, 90, False), "DOWNTREND")

    def test_warning_and_entry_signals_in_uptrend(self):
        candles, warn_idx, entry_idx = make_dip_then_rebound_candles()
        self.assertIsNotNone(warn_idx, "Expected a WARNING_PREPARE_LONG dip below 20")
        self.assertIsNotNone(entry_idx, "Expected an ENTRY_LONG cross back above 20")
        self.assertLess(warn_idx, entry_idx)

        cfg = make_test_config()
        warn_res = evaluate_symbol("BTC/USDT", "crypto", "4h", candles[:warn_idx], cfg)
        entry_res = evaluate_symbol("BTC/USDT", "crypto", "4h", candles[:entry_idx], cfg)

        self.assertEqual(warn_res.trend, "UPTREND")
        self.assertEqual(warn_res.signal_type, "WARNING_PREPARE_LONG")
        self.assertGreaterEqual(warn_res.prev_k, 20.0)
        self.assertLess(warn_res.curr_k, 20.0)

        self.assertEqual(entry_res.trend, "UPTREND")
        self.assertEqual(entry_res.signal_type, "ENTRY_LONG")
        self.assertLessEqual(entry_res.prev_k, 20.0)
        self.assertGreater(entry_res.curr_k, 20.0)

        text = format_alert(entry_res)
        self.assertIn("LONG ENTRY", text)
        self.assertIn("BTC/USDT", text)

    def test_signals_suppressed_in_downtrend(self):
        # Long signals must never fire in a downtrend, even if Stoch dips below 20 and rebounds
        candles = []
        base_ts = 1700000000
        for i in range(140):
            p = 400.0 - i * 1.5
            candles.append(
                Candle(
                    timestamp=base_ts + i * 14400,
                    open=p + 0.5,
                    high=p + 1.0,
                    low=p - 1.0,
                    close=p,
                    is_closed=True,
                )
            )
        # Mild bounce inside strong downtrend (stays well below 80 and stays in DOWNTREND)
        cfg = make_test_config()
        res = evaluate_symbol("EUR/USD", "forex", "1d", candles, cfg)
        self.assertEqual(res.trend, "DOWNTREND")
        self.assertIsNone(res.signal_type)

    def test_warning_and_entry_signals_in_downtrend(self):
        candles = []
        base_ts = 1700000000
        for i in range(140):
            p = 400.0 - i * 1.5
            candles.append(
                Candle(
                    timestamp=base_ts + i * 14400,
                    open=p + 0.5,
                    high=p + 1.0,
                    low=p - 1.0,
                    close=p,
                    is_closed=True,
                )
            )
        # Rally enough to push Stoch %K above 80 while EMA 20 < 50 < 100 stays bearish
        rally_start_ts = candles[-1].timestamp + 14400
        last_price = candles[-1].close
        rally_offsets = [2.0, 3.5, 5.0, 6.5, 8.0, 9.0, 10.0, 11.0]
        for i, off in enumerate(rally_offsets):
            p = last_price + off
            candles.append(
                Candle(
                    timestamp=rally_start_ts + i * 14400,
                    open=p - 0.5,
                    high=p + 1.0,
                    low=p - 1.0,
                    close=p,
                    is_closed=True,
                )
            )

        cfg = make_test_config()
        warn_idx = None
        for end in range(140, len(candles) + 1):
            res = evaluate_symbol("EUR/USD", "forex", "4h", candles[:end], cfg)
            if res and res.signal_type == "WARNING_PREPARE_SHORT" and warn_idx is None:
                warn_idx = end
                break

        # Resume downward so Stoch %K crosses back below 80
        drop_start_ts = candles[-1].timestamp + 14400
        drop_base = candles[-1].close
        for i in range(1, 10):
            p = drop_base - i * 2.5
            candles.append(
                Candle(
                    timestamp=drop_start_ts + i * 14400,
                    open=p + 1.0,
                    high=p + 1.5,
                    low=p - 1.0,
                    close=p,
                    is_closed=True,
                )
            )

        entry_idx = None
        for end in range(warn_idx or 140, len(candles) + 1):
            res = evaluate_symbol("EUR/USD", "forex", "4h", candles[:end], cfg)
            if res and res.signal_type == "ENTRY_SHORT":
                entry_idx = end
                break

        self.assertIsNotNone(warn_idx, "Expected a WARNING_PREPARE_SHORT rise above 80")
        self.assertIsNotNone(entry_idx, "Expected an ENTRY_SHORT cross back below 80")
        self.assertLess(warn_idx, entry_idx)

        warn_res = evaluate_symbol("EUR/USD", "forex", "4h", candles[:warn_idx], cfg)
        entry_res = evaluate_symbol("EUR/USD", "forex", "4h", candles[:entry_idx], cfg)

        self.assertEqual(warn_res.trend, "DOWNTREND")
        self.assertEqual(warn_res.signal_type, "WARNING_PREPARE_SHORT")
        self.assertLessEqual(warn_res.prev_k, 80.0)
        self.assertGreater(warn_res.curr_k, 80.0)

        self.assertEqual(entry_res.trend, "DOWNTREND")
        self.assertEqual(entry_res.signal_type, "ENTRY_SHORT")
        self.assertGreaterEqual(entry_res.prev_k, 80.0)
        self.assertLess(entry_res.curr_k, 80.0)

        text = format_alert(entry_res)
        self.assertIn("SHORT ENTRY", text)
        self.assertIn("EUR/USD", text)

    def test_unclosed_candle_ignored_by_default(self):
        candles = make_uptrend_candles(120)
        candles[-1].is_closed = False
        cfg = make_test_config()
        res_closed = evaluate_symbol("ETH/USDT", "crypto", "4h", candles, cfg, use_closed_candles_only=True)
        res_open = evaluate_symbol("ETH/USDT", "crypto", "4h", candles, cfg, use_closed_candles_only=False)
        self.assertEqual(res_closed.candle_time, candles[-2].timestamp)
        self.assertEqual(res_open.candle_time, candles[-1].timestamp)

    def test_resample_1h_to_4h(self):
        base = 1700006400  # divisible by 14400
        hourly = [
            Candle(base + 0 * 3600, 1.10, 1.12, 1.09, 1.11, 100, True),
            Candle(base + 1 * 3600, 1.11, 1.15, 1.10, 1.13, 150, True),
            Candle(base + 2 * 3600, 1.13, 1.14, 1.08, 1.12, 120, True),
            Candle(base + 3 * 3600, 1.12, 1.16, 1.11, 1.15, 130, True),
        ]
        four_h = resample_candles(hourly, 14400)
        self.assertEqual(len(four_h), 1)
        self.assertEqual(four_h[0].open, 1.10)
        self.assertEqual(four_h[0].high, 1.16)
        self.assertEqual(four_h[0].low, 1.08)
        self.assertEqual(four_h[0].close, 1.15)
        self.assertEqual(four_h[0].volume, 500)

    def test_alert_state_persistence_and_deduplication(self):
        candles, _, entry_idx = make_dip_then_rebound_candles()
        res = evaluate_symbol("BTC/USDT", "crypto", "4h", candles[:entry_idx], make_test_config())
        with tempfile.TemporaryDirectory() as tmp:
            state_path = str(Path(tmp) / "state.json")
            s1 = AlertState(state_path)
            self.assertFalse(s1.has_sent(res))
            s1.mark_sent(res)
            s1.save()

            s2 = AlertState(state_path)
            self.assertTrue(s2.has_sent(res))
            s2.reset()
            self.assertFalse(s2.has_sent(res))


if __name__ == "__main__":
    unittest.main()
