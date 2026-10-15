import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dashboard
from bybit_bot import ROOT, BotError
from chart_data import ChartData


class ChartTests(unittest.TestCase):
    def ticker(self, symbol="SOLUSDT", close="112"):
        return {"list": [{"symbol": symbol, "lastPrice": close}]}

    def test_short_views_share_samples_without_inventing_history(self):
        feed = ChartData()
        with patch("chart_data.Bybit") as api, patch("chart_data.time.time", return_value=1000):
            api.return_value.request.return_value = self.ticker()
            one = feed.fetch("paper", "SOLUSDT", 1)
            thirty = feed.fetch("live", "SOLUSDT", 30)
            self.assertEqual(len(one["points"]), 1)
            self.assertEqual(len(thirty["points"]), 1)
            self.assertEqual(api.return_value.request.call_count, 1)
            self.assertEqual(api.call_args.args, ("paper",))
        with patch("chart_data.Bybit") as api, patch("chart_data.time.time", return_value=1040):
            api.return_value.request.return_value = self.ticker(close="113")
            result = feed.fetch("paper", "SOLUSDT", 1)
            self.assertEqual([p["time"] for p in result["points"]], [1000000, 1040000])
            thirty = feed.fetch("paper", "SOLUSDT", 30)
            self.assertEqual(len(thirty["points"]), 2)

    def test_cache_separates_pair_venue_and_candle_interval(self):
        feed = ChartData()
        rows = [["1000", "1", "1", "1", "1", "1"]]
        with patch("chart_data.Bybit") as api, patch("chart_data.time.time", return_value=1000):
            api.return_value.candles.return_value = rows
            feed.fetch("paper", "SOLUSDT", 60)
            feed.fetch("live", "SOLUSDT", 60)
            self.assertEqual(api.return_value.candles.call_count, 1)
            feed.fetch("testnet", "SOLUSDT", 60)
            feed.fetch("paper", "BTCUSDT", 60)
            feed.fetch("paper", "SOLUSDT", 300)
            feed.fetch("paper", "SOLUSDT", 86400)
            self.assertEqual(api.return_value.candles.call_count, 5)
            api.return_value.candles.assert_called_with("SOLUSDT", "D", 120)

    def test_invalid_quotes_and_modes_are_rejected(self):
        for quote in (self.ticker(close="nan"), self.ticker(close="0"), self.ticker(symbol="BTCUSDT")):
            with patch("chart_data.Bybit") as api:
                api.return_value.request.return_value = quote
                with self.assertRaises(BotError): ChartData().fetch("paper", "SOLUSDT", 1)
        for mode, seconds in (("demo", 1), ("paper", 2), ("futures", 60)):
            with self.assertRaises(BotError): ChartData().fetch(mode, "SOLUSDT", seconds)

    def test_failure_does_not_return_old_prices_as_fresh(self):
        feed = ChartData()
        with patch("chart_data.Bybit") as api, patch("chart_data.time.time", return_value=1000):
            api.return_value.request.return_value = self.ticker()
            feed.fetch("paper", "SOLUSDT", 1)
        with patch("chart_data.Bybit") as api, patch("chart_data.time.time", return_value=1005):
            api.return_value.request.side_effect = BotError("Connection unavailable")
            with self.assertRaises(BotError): feed.fetch("paper", "SOLUSDT", 1)

    def test_demo_stays_offline_and_chart_does_not_change_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = (ROOT / "config.json").read_text()
            (root / "config.json").write_text(original)
            with patch("dashboard.ROOT", root), patch("chart_data.Bybit") as api:
                controller = dashboard.Controller()
                self.assertEqual(controller.chart("demo", 1)["points"], [])
                for seconds in (60, 300, 3600, 86400):
                    self.assertEqual(len(controller.chart("demo", seconds)["points"]), 120)
                api.assert_not_called()
                self.assertFalse(controller.running())
                self.assertEqual((root / "config.json").read_text(), original)


if __name__ == "__main__":
    unittest.main()
