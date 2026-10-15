import json
from pathlib import Path
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bybit_stream import SpotStream
from bybit_bot import BotError, Bybit, D, Engine, ROOT, Store, load_config
from research import DemoAPI


class FakeSocket:
    def __init__(self):
        self.sent, self.closed = [], False
    def send(self, message): self.sent.append(json.loads(message))
    def close(self): self.closed = True


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time() * 1000)
        self.mono = 100.0
        self.clock = patch("bybit_stream.time.monotonic", side_effect=lambda: self.mono)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.feed = SpotStream("paper", "BTCUSDT", 15, 208, exchange_now=lambda: self.now)
        self.app = FakeSocket()
        self.feed.app = self.app
        self.feed._on_open(self.app)
        self.ack()

    def ack(self): self.message({"op": "subscribe", "success": True})
    def message(self, message): self.feed._on_message(self.app, json.dumps(message))
    def book(self, ts=None, seq=20, update=2):
        return {"topic": "orderbook.1.BTCUSDT", "type": "snapshot", "ts": ts or self.now,
                "data": {"s": "BTCUSDT", "u": update, "seq": seq,
                         "b": [["100", "1"]], "a": [["100.1", "2"]]}}
    def rows(self, count=208):
        last = (self.now - 1000) // 900000 * 900000 - 900000
        return [[str(last - (count-i-1)*900000), "100", "101", "99", "100", "10", "0"] for i in range(count)]
    def candle(self, start=None, confirmed=True):
        start = int(self.rows()[-1][0]) if start is None else start
        return {"topic": "kline.15.BTCUSDT", "ts": self.now, "data": [
            {"start": start, "interval": "15", "confirm": confirmed, "open": "100",
             "high": "101", "low": "99", "close": "100.5", "volume": "10", "turnover": "1000"}]}

    def test_endpoints_follow_mode(self):
        self.assertEqual(SpotStream("live", "BTCUSDT", 15, 208).url, self.feed.url)
        self.assertIn("stream-testnet.bybit.com", SpotStream("testnet", "BTCUSDT", 15, 208).url)
        with self.assertRaises(ValueError): SpotStream("demo", "BTCUSDT", 15, 208)

    def test_subscription_has_only_public_topics(self):
        self.assertEqual(self.app.sent, [{"op": "subscribe", "args": ["orderbook.1.BTCUSDT", "kline.15.BTCUSDT"]}])

    def test_subscription_ack_required(self):
        self.feed._on_open(self.app)
        self.message(self.book())
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_rejected_subscription_closes(self):
        self.message({"op": "subscribe", "success": False})
        self.assertTrue(self.app.closed)
        self.assertEqual(self.feed.snapshot()["error"], "WebSocket subscription rejected")

    def test_fresh_snapshot_supplies_bid_ask(self):
        self.message(self.book())
        self.assertEqual(self.feed.snapshot()["quote"], (D(100), D("100.1")))

    def test_local_clock_age_expires(self):
        self.message(self.book()); self.mono += 6
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_exchange_timestamp_age_expires(self):
        self.message(self.book()); self.now += 6000
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_replayed_snapshot_cannot_extend_freshness(self):
        snapshot = self.book(); self.message(snapshot)
        self.mono += 4; self.message(snapshot); self.mono += 2
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_old_sequence_ignored_and_service_reset_accepted(self):
        self.message(self.book()); self.now += 100
        self.message(self.book(seq=1))
        self.assertEqual(self.feed.snapshot()["quote_timestamp"], self.now-100)
        self.message(self.book(seq=1, update=1))
        self.assertEqual(self.feed.snapshot()["quote_timestamp"], self.now)

    def test_stale_and_future_messages_rejected(self):
        self.message(self.book(ts=self.now-6000)); self.message(self.book(ts=self.now+3000))
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_bad_book_invalidates_existing_quote(self):
        self.message(self.book())
        message=self.book(); message["data"]["a"]=[]
        self.message(message)
        self.assertFalse(self.feed.snapshot()["fresh"])

    def test_unconfirmed_candles_ignored(self):
        self.message(self.candle(confirmed=False))
        self.assertEqual(self.feed.bars, {})

    def test_confirmed_candle_is_immutable_and_duplicates_deduplicated(self):
        candle = self.candle(); self.message(candle)
        candle["data"][0]["close"]="100.9"; self.message(candle)
        self.assertEqual(len(self.feed.bars), 1)
        self.assertEqual(next(iter(self.feed.bars.values()))[4], "100.5")

    def test_future_confirmed_candle_rejected(self):
        self.message(self.candle(start=self.now//900000*900000))
        self.assertEqual(self.feed.bars, {})

    def test_history_seed_merges_confirmed_stream_candles(self):
        self.message(self.candle())
        self.assertTrue(self.feed.seed_history(self.rows(), self.feed.generation, self.now))
        self.assertEqual(self.feed.history(self.now, 130)[-1][4], "100.5")

    def test_gapped_history_requires_recovery(self):
        rows=self.rows(); del rows[-2]
        self.feed.seed_history(rows, self.feed.generation, self.now)
        self.assertIsNone(self.feed.history(self.now, 130))

    def test_disconnect_invalidates_quote_and_history(self):
        self.message(self.book()); self.feed.seed_history(self.rows(), self.feed.generation, self.now)
        self.feed._on_close(self.app)
        self.assertFalse(self.feed.snapshot()["fresh"])
        self.assertFalse(self.feed.snapshot()["history_ready"])

    def test_old_rest_seed_rejected_after_reconnect(self):
        generation=self.feed.generation
        self.feed._on_open(self.app); self.ack()
        self.assertFalse(self.feed.seed_history(self.rows(), generation, self.now))

    def test_api_uses_stream_without_rest_quote_calls(self):
        api=Bybit("paper"); api.stream=self.feed; self.message(self.book())
        with patch.object(api, "request") as rest:
            self.assertEqual(api.quote("BTCUSDT"), (D(100),D("100.1")))
            rest.assert_not_called()
        self.assertEqual(api.quote_source, "websocket")

    def test_candle_bootstrap_is_cached(self):
        api=Bybit("paper"); api.stream=self.feed
        with patch.object(api, "request", return_value={"list":self.rows()}) as rest:
            self.assertEqual(len(api.candles("BTCUSDT",15,208)),208)
            api.candles("BTCUSDT",15,208)
            self.assertEqual(rest.call_count,1)

    def test_stale_stream_blocks_entries_but_rest_can_trigger_exit(self):
        c=load_config(ROOT/"config.json"); c["model_filter"]=False
        api=Bybit("paper"); api.stream=self.feed
        with tempfile.TemporaryDirectory() as temp:
            with Store(Path(temp)/"state.sqlite3","test",D(100)) as store:
                store.s.update(qty="0.1",cost="10",cash="90")
                engine=Engine(c,api,store,DemoAPI(c).instrument("BTCUSDT"),Path(temp))
                with patch.object(api,"request",return_value={"list":[{"bid1Price":"97","ask1Price":"97.1"}]}) as rest:
                    engine.tick()
                self.assertEqual(store.s["orders"],1)
                self.assertEqual(D(store.s["qty"]),0)
                self.assertEqual(store.events()[0]["reason"],"stop-loss")
                self.assertEqual(rest.call_count,1)
                self.assertFalse(api.allow_entry())

    def test_stream_entry_gate_precedes_order_intent(self):
        c=load_config(ROOT/"config.json"); c["model_filter"]=False
        api=Bybit("testnet","key","secret"); api.stream=self.feed
        with tempfile.TemporaryDirectory() as temp:
            with Store(Path(temp)/"state.sqlite3","test",D(100)) as store:
                engine=Engine(c,api,store,DemoAPI(c).instrument("BTCUSDT"),Path(temp))
                with patch.object(api,"request") as rest:
                    engine.submit("Buy",D("0.1"),D(100),D("100.1"),"test")
                    rest.assert_not_called()
                self.assertIsNone(store.s["pending"])

    def test_reconnect_during_processing_defers_order_before_intent(self):
        api=Bybit("paper"); api.stream=self.feed
        self.message(self.book()); api.quote("BTCUSDT")
        self.feed._on_open(self.app); self.ack(); self.message(self.book())
        with self.assertRaises(BotError): api.assert_quote_fresh(D(100),D("100.1"))

    def test_network_session_preserves_tls_verification(self):
        kwargs_seen={}
        feed=self.feed
        class Socket(FakeSocket):
            def __init__(self,url,**kwargs):
                super().__init__(); self.callbacks=kwargs
            def run_forever(self,**kwargs):
                kwargs_seen.update(kwargs); self.callbacks["on_open"](self)
                feed.stop_event.set()
        feed.factory=Socket; feed._run()
        self.assertEqual(kwargs_seen["sslopt"]["cert_reqs"],ssl.CERT_REQUIRED)
        self.assertEqual(kwargs_seen["ping_interval"],20)
        self.assertEqual(kwargs_seen["ping_timeout"],10)
        self.assertFalse(feed.snapshot()["fresh"])

    def test_public_stream_check_never_submits_orders(self):
        c=load_config(ROOT/"config.json")
        api=Bybit("paper"); api.stream=self.feed; self.message(self.book())
        with patch.object(api,"request",return_value={"list":self.rows()}) as rest:
            api.check_stream(c)
        self.assertTrue(api.allow_entry())
        self.assertEqual(rest.call_count,1)
        self.assertEqual(rest.call_args.args[0],"GET")

    def test_callbacks_from_old_socket_cannot_disconnect_new_connection(self):
        old=FakeSocket(); self.message(self.book())
        self.feed._on_close(old); self.feed._on_error(old,ValueError())
        self.assertTrue(self.feed.snapshot()["fresh"])

    def test_close_stops_background_workers(self):
        feed=SpotStream("paper","BTCUSDT",15,208)
        class Socket(FakeSocket):
            def __init__(self,url,**kwargs):
                super().__init__(); self.callbacks=kwargs
            def run_forever(self,**kwargs):
                self.callbacks["on_open"](self)
                feed.stop_event.wait(5)
        feed.factory=Socket
        feed.start(); feed.close()
        self.assertFalse(feed.worker.is_alive())
        self.assertFalse(feed.heartbeat_worker.is_alive())

    def test_heartbeat_sends_application_ping(self):
        class Stop:
            calls=0
            def wait(self,seconds):
                self.calls+=1
                return self.calls>1
        self.message(self.book()); self.feed.stop_event=Stop()
        self.feed._heartbeat()
        self.assertEqual(self.app.sent[-1],{"op":"ping"})

    def test_heartbeat_closes_stalled_quote_connection(self):
        class Stop:
            calls=0
            def wait(self,seconds):
                self.calls+=1
                return self.calls>1
        self.message(self.book()); self.mono+=21; self.feed.stop_event=Stop()
        self.feed._heartbeat()
        self.assertTrue(self.app.closed)

    def test_failed_connects_back_off_instead_of_spinning(self):
        delays=[]
        class Stop:
            stopped=False
            def is_set(self): return self.stopped
            def wait(self,delay):
                delays.append(delay)
                self.stopped=len(delays)>=3
        class Socket:
            def __init__(self,*args,**kwargs): pass
            def run_forever(self,**kwargs): raise OSError("test connection failure")
        self.mono=10000
        self.feed.factory=Socket; self.feed.stop_event=Stop()
        self.feed._run()
        self.assertEqual(delays,[1,2,4])


if __name__ == "__main__": unittest.main()
