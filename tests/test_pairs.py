import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bybit_bot import BotError, Bybit, D, ROOT, Store, load_config
from dashboard import Controller
from markets import CANDIDATES, discover
from research import DemoAPI, demo_rows, read_csv, write_csv


def instrument(symbol, status="Trading", quote="USDT"):
    return {"symbol": symbol, "baseCoin": symbol[:-4], "quoteCoin": quote, "status": status}


def ticker(symbol, turnover="1000", bid="1", ask="1.001", change="0.12"):
    return {"symbol": symbol, "turnover24h": turnover, "bid1Price": bid,
            "ask1Price": ask, "price24hPcnt": change}


class DiscoveryTests(unittest.TestCase):
    def api(self, instruments, tickers, mode="paper"):
        api = Mock(mode=mode)
        api.request.side_effect = [{"list": instruments}, {"list": tickers}]
        return api

    def test_sort_by_quote_turnover_not_coin_volume_or_price_change(self):
        api = self.api([instrument("ETHUSDT"), instrument("SOLUSDT")],
                       [ticker("ETHUSDT", "3000", change="-0.02"), ticker("SOLUSDT", "2000", change="0.5")])
        result = discover(api)
        self.assertEqual([r["symbol"] for r in result["pairs"]], ["ETHUSDT", "SOLUSDT"])
        self.assertEqual(result["pairs"][0]["change_percent"], "-2.00")
        self.assertEqual(result["venue"], "mainnet")
        self.assertTrue(result["verified"])
        self.assertTrue(all(len(call.args) == 3 for call in api.request.call_args_list))
        self.assertTrue(all(call.args[0] == "GET" for call in api.request.call_args_list))

    def test_excludes_stablecoin_inactive_other_quote_and_unlisted_pairs(self):
        rows = [instrument("BTCUSDT"), instrument("USDCUSDT"), instrument("BADUSDT", "PendingOpen"),
                instrument("ETHUSDC", quote="USDC")]
        result = discover(self.api(rows, [ticker(s) for s in ("BTCUSDT", "USDCUSDT", "BADUSDT", "ETHUSDC", "FAKEUSDT")]))
        self.assertEqual([r["symbol"] for r in result["pairs"]], ["BTCUSDT"])

    def test_invalid_quotes_and_nonfinite_or_zero_turnover_are_skipped(self):
        symbols = ["GOODUSDT", "ZEROUSDT", "NANUSDT", "CROSSUSDT", "EMPTYUSDT"]
        result = discover(self.api([instrument(s) for s in symbols], [ticker("GOODUSDT"),
            ticker("ZEROUSDT", "0"), ticker("NANUSDT", "NaN"), ticker("CROSSUSDT", bid="2", ask="1"),
            ticker("EMPTYUSDT", bid="0")]))
        self.assertEqual([r["symbol"] for r in result["pairs"]], ["GOODUSDT"])

    def test_low_price_precision_and_testnet_venue(self):
        r = discover(self.api([instrument("PEPEUSDT")], [ticker("PEPEUSDT", bid="0.000009", ask="0.00000901")], "testnet"))
        self.assertEqual(r["venue"], "testnet")
        self.assertGreater(D(r["pairs"][0]["spread_percent"]), 0)

    def test_limit_duplicate_symbol_and_malformed_rows(self):
        api = self.api([None, instrument("BTCUSDT"), instrument("ETHUSDT")],
                       [None, {"symbol": []}, ticker("BTCUSDT", "1"), ticker("BTCUSDT", "5"), ticker("ETHUSDT", "10")])
        self.assertEqual([r["symbol"] for r in discover(api, 1)["pairs"]], ["ETHUSDT"])

    def test_empty_and_malformed_lists_fail_explicitly(self):
        with self.assertRaises(BotError):
            discover(self.api([], []))
        api = Mock(mode="paper"); api.request.side_effect = [None, {"list": []}]
        with self.assertRaises(BotError):
            discover(api)


class PairControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.original = json.loads((ROOT / "config.json").read_text())
        self.original["model_filter"] = True
        (self.root / "config.json").write_text(json.dumps(self.original))
        self.root_patch = patch("dashboard.ROOT", self.root); self.root_patch.start()
        self.controller = Controller()

    def tearDown(self):
        self.root_patch.stop(); self.temp.cleanup()

    def state(self, **values):
        store = Store(self.controller.runtime / "live-BTCUSDT.sqlite3", "test", D(100))
        store.s.update(values); store.save("test", {}); store.db.close()

    def read_config(self):
        return json.loads((self.root / "config.json").read_text())

    def select(self, symbol="ETHUSDT", mode="paper"):
        return self.controller.update_config({"symbol": symbol}, pair_mode=mode)

    def test_pair_change_validates_venue_turns_model_off_and_archives_flat_records(self):
        self.state()
        with patch("dashboard.Bybit") as api:
            self.select()
            api.assert_called_once_with("paper")
            api.return_value.instrument.assert_called_once_with("ETHUSDT")
        self.assertEqual(self.read_config()["symbol"], "ETHUSDT")
        self.assertFalse(self.read_config()["model_filter"])
        self.assertFalse(list(self.controller.runtime.glob("*.sqlite3")))
        self.assertEqual(len(list(self.controller.runtime.glob("archive/*/*.sqlite3"))), 1)
        self.assertEqual(self.read_config()["budget_usdt"], self.original["budget_usdt"])

    def test_testnet_validation_uses_testnet(self):
        with patch("dashboard.Bybit") as api:
            self.select(mode="testnet")
            api.assert_called_once_with("testnet")

    def test_demo_pair_change_needs_no_network(self):
        with patch("dashboard.Bybit") as api:
            self.select(mode="demo"); api.assert_not_called()
        self.assertEqual(self.read_config()["symbol"], "ETHUSDT")

    def test_failed_validation_keeps_config_and_journal_and_cleans_proposal(self):
        self.state()
        with patch("dashboard.Bybit") as api:
            api.return_value.instrument.side_effect = BotError("network unavailable")
            with self.assertRaises(BotError): self.select()
        self.assertEqual(self.read_config(), self.original)
        self.assertTrue(list(self.controller.runtime.glob("*.sqlite3")))
        self.assertFalse((self.root / "config.proposed.json").exists())
        self.assertFalse((self.controller.runtime / "archive").exists())

    def test_holdings_dust_and_pending_orders_each_block_pair_change(self):
        for values in ({"qty": "1"}, {"dust_qty": "0.0000001"}, {"pending": {"link": "unknown"}}):
            with self.subTest(values=values):
                path = self.controller.runtime / "live-BTCUSDT.sqlite3"
                path.unlink(missing_ok=True)
                self.state(**values)
                with patch("dashboard.Bybit") as api:
                    with self.assertRaises(BotError): self.select()
                    api.assert_not_called()
                self.assertEqual(self.read_config(), self.original)

    def test_another_mode_with_holdings_also_blocks(self):
        self.state(qty="1")
        with self.assertRaises(BotError): self.select(mode="demo")

    def test_running_engine_and_research_block(self):
        self.controller.process = Mock(); self.controller.process.poll.return_value = None
        with self.assertRaises(BotError): self.select()
        self.controller.process = None
        self.controller.research_process = Mock(); self.controller.research_process.poll.return_value = None
        with self.assertRaises(BotError): self.select()

    def test_same_pair_does_not_reset_journal_or_disable_model(self):
        self.state()
        with patch("dashboard.Bybit") as api:
            self.select(symbol=self.original["symbol"]); api.assert_not_called()
        self.assertEqual(self.read_config(), self.original)
        self.assertTrue(list(self.controller.runtime.glob("*.sqlite3")))

    def test_invalid_symbol_and_unsupported_mode_are_rejected(self):
        for symbol in ("ETHUSDC", "ethusdt", "../ETHUSDT", None):
            with self.subTest(symbol=symbol), patch("dashboard.Bybit") as api:
                with self.assertRaises(BotError): self.select(symbol=symbol)
                api.assert_not_called()
        with self.assertRaises(BotError): self.select(mode="futures")
        self.assertEqual(self.read_config(), self.original)

    def test_symbol_cannot_bypass_pair_endpoint_via_general_config(self):
        with self.assertRaises(BotError): self.controller.update_config({"symbol": "ETHUSDT"})

    def test_market_cache_is_per_venue_and_force_refreshes(self):
        with patch("dashboard.discover", return_value={"fetched_at": int(time.time()), "pairs": [], "verified": True}) as fetch:
            self.controller.markets("paper"); self.controller.markets("live")
            self.assertEqual(fetch.call_count, 1)
            self.controller.markets("testnet"); self.assertEqual(fetch.call_count, 2)
            self.controller.markets("paper", force=True); self.assertEqual(fetch.call_count, 3)

    def test_failed_refresh_is_not_presented_as_live_or_cached_trending(self):
        with patch("dashboard.discover", side_effect=BotError("network timeout")):
            result = self.controller.markets("paper", force=True)
        self.assertFalse(result["verified"])
        self.assertIsNone(result["fetched_at"])
        self.assertEqual([p["symbol"] for p in result["pairs"]], list(CANDIDATES))
        self.assertFalse(self.controller.market_cache)

    def test_public_instrument_rejects_wrong_symbol_returned(self):
        api = Bybit("paper")
        with patch.object(api, "request", return_value={"list": [instrument("BTCUSDT")]}):
            with self.assertRaises(BotError): api.instrument("ETHUSDT")

    def test_old_market_candles_cannot_train_or_replay_as_new_pair(self):
        c = load_config(ROOT / "config.json")
        csv = self.root / "market.csv"
        write_csv(csv, demo_rows(240), {"source": "Bybit public API mainnet", "symbol": "ETHUSDT"})
        with self.assertRaisesRegex(BotError, "another pair"):
            read_csv(csv, c)

    def test_synthetic_candles_still_support_practice_after_switch(self):
        c = load_config(ROOT / "config.json"); c["symbol"] = "ETHUSDT"
        csv = self.root / "demo.csv"
        write_csv(csv, demo_rows(240), {"source": "SYNTHETIC DEMO", "symbol": "BTCUSDT"})
        self.assertEqual(len(read_csv(csv, c)[0]), 240)

    def test_alternative_pair_demo_executes_and_accounts_for_roundtrip(self):
        from bybit_bot import Engine
        c = load_config(ROOT / "config.json"); c.update(symbol="PEPEUSDT", cooldown_seconds=0)
        api = DemoAPI(c)
        with Store(self.root / "demo-PEPEUSDT.sqlite3", "pepe-test", D(100)) as store:
            engine = Engine(c, api, store, api.instrument(c["symbol"]), self.root)
            for _ in range(250): engine.tick()
            fills = [e for e in store.events(1000) if e["kind"] == "fill"]
            self.assertTrue(any(e["side"] == "Buy" for e in fills))
            self.assertTrue(any(e["side"] == "Sell" for e in fills))
            self.assertIsNone(store.s["pending"])


if __name__ == "__main__":
    unittest.main()
