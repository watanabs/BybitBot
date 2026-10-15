import hashlib
import hmac
from http.server import ThreadingHTTPServer
import json
import os
import socket
import ssl
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bybit_bot import BotError, Bybit, D, Engine, ProcessLock, ROOT, Store, closed_signal, entry_qty, load_config
from dashboard import make_handler
from research import DemoAPI, demo_rows, features_and_signals, fit, load_model, probability, replay, signature, train


class FakeAPI:
    mode = "testnet"
    offset = 0
    def __init__(self):
        self.found, self.calls = None, []
    def order(self, *args):
        return self.found
    def request(self, *args):
        self.calls.append(args)
        raise BotError("Simulated timeout")
    def quote(self, *args):
        return D("97"), D("97.1")
    def wallet(self, *args):
        return {"BTC": D("1"), "USDT": D("100")}
    def candles(self, *args):
        raise AssertionError("Exit must not depend on candle retrieval")


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.c = load_config(ROOT / "config.json")
        self.c["model_filter"] = False
        self.s = Store(self.path / "state.sqlite3", "test", D(100))
        self.api = FakeAPI()
        self.i = DemoAPI(self.c).instrument("BTCUSDT")
        self.engine = Engine(self.c, self.api, self.s, self.i, self.path)

    def tearDown(self):
        self.s.db.close()
        self.temp.cleanup()

    def intent(self, side="Buy", qty="0.1"):
        self.s.s["pending"] = {"link": "test-1", "side": side, "symbol": "BTCUSDT", "qty": qty,
                              "reason": "test", "time": int(time.time()), "bar": None}
        self.s.save()

    def fill(self, side="Buy", qty="0.1", value="10", fees=None):
        return {"orderLinkId": "test-1", "symbol": "BTCUSDT", "side": side, "cumExecQty": qty,
                "cumExecValue": value, "cumFeeDetail": fees if fees is not None else {"USDT": "0.01"}, "orderStatus": "Filled"}

    def test_risk_size_respects_allowance(self):
        qty=entry_qty(self.c,self.i["lotSizeFilter"],D(100),D(100),D(100))
        worst=D(100)*(1+self.c["slippage_percent"]/100)
        risk=self.c["stop_loss_fraction"]+2*self.c["fee_reserve_fraction"]+2*self.c["slippage_percent"]/100
        self.assertLessEqual(qty*worst* risk,D(100)*self.c["risk_fraction"])
        self.assertLessEqual(qty*worst,self.c["max_order_usdt"])

    def test_skip_below_exchange_minimum(self):
        self.assertEqual(entry_qty(self.c,self.i["lotSizeFilter"],D(1),D(1),D(100)),0)

    def test_existing_dust_reduces_exposure_capacity(self):
        self.assertEqual(entry_qty(self.c,self.i["lotSizeFilter"],D(100),D(100),D(100),D(25)),0)

    def test_buy_accounts_for_base_coin_fee(self):
        self.intent();self.s.apply_fill(self.fill(fees={"BTC":"0.0001"}),"BTC","USDT")
        self.assertEqual(D(self.s.s["qty"]),D("0.0999"))
        self.assertEqual(D(self.s.s["cash"]),90)
        self.assertEqual(self.s.events()[0]["kind"],"fill")

    def test_sell_realized_pnl_after_quote_fee(self):
        self.s.s.update(qty="0.1",cost="10",cash="90")
        self.intent("Sell");self.s.apply_fill(self.fill("Sell",value="12",fees={"USDT":"0.012"}),"BTC","USDT")
        self.assertEqual(D(self.s.s["realized_pnl"]),D("1.988"))
        self.assertEqual(D(self.s.s["cash"]),D("101.988"))

    def test_partial_cancel_records_actual_inventory(self):
        self.intent();self.s.apply_fill(self.fill(qty="0.04",value="4",fees={"USDT":"0.004"}),"BTC","USDT")
        self.assertEqual(D(self.s.s["qty"]),D("0.04"))

    def test_same_fill_cannot_apply_twice(self):
        self.intent();self.s.apply_fill(self.fill(),"BTC","USDT")
        cash=self.s.s["cash"];self.s.apply_fill(self.fill(),"BTC","USDT")
        self.assertEqual(cash,self.s.s["cash"])
        self.assertEqual(self.s.s["orders"],1)

    def test_unknown_fee_currency_keeps_pending_lock(self):
        self.intent()
        with self.assertRaises(BotError):self.s.apply_fill(self.fill(fees={"MNT":"1"}),"BTC","USDT")
        self.assertIsNotNone(self.s.s["pending"])
        self.assertEqual(self.s.s["qty"],"0")

    def test_missing_fee_details_keeps_pending_lock(self):
        self.intent();f=self.fill();del f["cumFeeDetail"]
        with self.assertRaises(BotError):self.s.apply_fill(f,"BTC","USDT")
        self.assertIsNotNone(self.s.s["pending"])

    def test_order_identity_mismatch_rejected(self):
        self.intent();f=self.fill();f["symbol"]="ETHUSDT"
        with self.assertRaises(BotError):self.s.apply_fill(f,"BTC","USDT")

    def test_timeout_persists_intent_before_post(self):
        with self.assertRaises(BotError):self.engine.submit("Buy",D("0.1"),D(100),D(100),"test")
        restored=Store(self.path/"state.sqlite3","test",D(100))
        self.assertIsNotNone(restored.s["pending"])
        self.assertEqual(len(self.api.calls),1)
        restored.db.close()
        self.assertFalse(self.engine.reconcile())
        self.assertEqual(len(self.api.calls),1)

    def test_closed_order_reconciles_once(self):
        self.intent();self.api.found=self.fill()
        self.assertTrue(self.engine.reconcile());self.assertTrue(self.engine.reconcile())
        self.assertEqual(self.s.s["orders"],1)

    def test_stop_loss_still_executes_when_entries_paused(self):
        self.api.mode="paper";self.s.s.update(qty="0.1",cost="10",cash="90")
        (self.path/"STOP").touch();self.engine.tick()
        self.assertEqual(self.s.s["qty"],"0.0")
        self.assertEqual(self.s.events()[0]["reason"],"stop-loss")

    def test_stop_file_blocks_buy_submission(self):
        (self.path/"STOP").touch();self.engine.submit("Buy",D("0.1"),D(100),D(100),"test")
        self.assertEqual(self.api.calls,[])
        self.assertIsNone(self.s.s["pending"])

    def test_paper_crash_replays_persisted_synthetic_fill(self):
        self.api.mode="paper"
        original=self.s.apply_fill
        with patch.object(self.s,"apply_fill",side_effect=BotError("crash")):
            with self.assertRaises(BotError):self.engine.submit("Buy",D("0.1"),D(100),D(100),"test")
        self.assertIsNotNone(self.s.s["pending"]["paper_fill"])
        self.engine.reconcile();self.assertIsNone(self.s.s["pending"])
        self.assertEqual(self.s.s["orders"],1)

    def test_daily_loss_latches_until_next_utc_day(self):
        from datetime import datetime,timezone,timedelta
        now=datetime(2026,10,6,tzinfo=timezone.utc)
        self.s.risk_day(D(100),D("0.02"),now)
        self.s.s["cash"]="97"
        self.assertTrue(self.s.risk_day(D(100),D("0.02"),now))
        self.s.s["cash"]="100"
        self.assertTrue(self.s.risk_day(D(100),D("0.02"),now))
        self.assertFalse(self.s.risk_day(D(100),D("0.02"),now+timedelta(days=1)))

    def test_drawdown_halt_does_not_reset_next_day(self):
        from datetime import datetime,timezone,timedelta
        now=datetime(2026,10,6,tzinfo=timezone.utc)
        self.s.s["cash"]="94"
        self.assertTrue(self.s.risk_day(D(100),D("0.02"),now))
        self.s.s["cash"]="100"
        self.assertTrue(self.s.risk_day(D(100),D("0.02"),now+timedelta(days=1)))

    def test_sqlite_transaction_rolls_back_state_when_event_fails(self):
        self.s.s["cash"]="80"
        with self.assertRaises(TypeError):self.s.save("test",{"bad":object()})
        self.assertEqual(json.loads(self.s.db.execute("SELECT payload FROM state").fetchone()[0])["cash"],"100")

    def test_context_change_blocked(self):
        with self.assertRaises(BotError):Store(self.path/"state.sqlite3","different",D(100))

    def test_concurrent_engine_blocked(self):
        with ProcessLock(self.path/"bot.lock"):
            with self.assertRaises(BotError):
                with ProcessLock(self.path/"bot.lock"):pass

    def test_unclosed_candle_not_used(self):
        rows=demo_rows(240);now=int(rows[-1][0])+900000+2000
        baseline=closed_signal(rows,now,15,12,26)
        new=list(rows[-1]);new[0]=str(int(new[0])+900000);new[4]="999999999"
        self.assertEqual(baseline,closed_signal(rows+[new],now,15,12,26))

    def test_gap_in_candles_blocked(self):
        rows=demo_rows(240);del rows[-4]
        with self.assertRaises(BotError):closed_signal(rows,int(rows[-1][0])+902000,15,12,26)

    def test_demo_end_to_end_roundtrip_and_journal(self):
        self.c["cooldown_seconds"]=0
        api=DemoAPI(self.c)
        engine=Engine(self.c,api,self.s,self.i,self.path)
        for _ in range(250):engine.tick()
        fills=[e for e in self.s.events(1000) if e["kind"]=="fill"]
        self.assertTrue(any(e["side"]=="Buy" for e in fills))
        self.assertTrue(any(e["side"]=="Sell" for e in fills))
        self.assertIsNone(self.s.s["pending"])
        self.assertGreaterEqual(D(self.s.s["cash"]),0)

    def test_invalid_price_candle_rejected(self):
        rows=demo_rows(240);rows[-1][4]="-1"
        with self.assertRaises(BotError):closed_signal(rows,int(rows[-1][0])+902000,15,12,26)

    def test_live_and_paper_post_gates(self):
        with patch.dict(os.environ,{"BYBIT_ENABLE_LIVE":"NO"}),patch("bybit_bot.urlopen") as network:
            for mode in ("paper","live"):
                with self.assertRaises(BotError):Bybit(mode).request("POST","/v5/order/create")
            network.assert_not_called()

    def test_hmac_signs_exact_query_sent(self):
        class Response:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,*args):return b'{"retCode":0,"result":{}}'
        with patch("bybit_bot.time.time",return_value=1000),patch("bybit_bot.urlopen",return_value=Response()) as network:
            Bybit("testnet","key","secret").request("GET","/v5/order/realtime",{"symbol":"BTCUSDT","category":"spot"},True)
            req=network.call_args.args[0]
            text="1000000key5000category=spot&symbol=BTCUSDT"
            expected=hmac.new(b"secret",text.encode(),hashlib.sha256).hexdigest()
            self.assertEqual(req.get_header("X-bapi-sign"),expected)
            self.assertTrue(req.full_url.endswith("category=spot&symbol=BTCUSDT"))


class ConnectionTests(unittest.TestCase):
    def failure(self, error, method="GET"):
        with patch("bybit_bot.urlopen", side_effect=error) as network:
            with self.assertRaises(BotError) as caught:
                Bybit("testnet", "private-key", "private-secret").request(method, "/v5/market/time")
            self.assertEqual(network.call_count, 1)
        return str(caught.exception)

    def test_certificate_failure_is_actionable_and_sanitized(self):
        message = self.failure(URLError(ssl.SSLCertVerificationError("private-secret")))
        self.assertIn("TLS certificate verification failed", message)
        self.assertIn("network/ISP HTTPS filtering", message)
        self.assertIn("Keep certificate verification enabled", message)
        if sys.platform == "darwin":
            self.assertIn("Install Certificates.command", message)
        else:
            self.assertNotIn("Install Certificates.command", message)
        self.assertNotIn("private-secret", message)
        self.assertNotIn("reconcile pending orders", message)

    def test_http_status_visible_without_response_body(self):
        message = self.failure(HTTPError("https://example.com/private-key", 403, "private-secret", {}, None))
        self.assertIn("HTTP 403", message)
        self.assertNotIn("private-key", message)
        self.assertNotIn("private-secret", message)

    def test_dns_failure_identified(self):
        self.assertIn("DNS lookup failed", self.failure(URLError(socket.gaierror(-2, "private-secret"))))

    def test_timeout_identified(self):
        self.assertIn("timed out", self.failure(URLError(TimeoutError())))

    def test_failed_post_retains_uncertainty_and_is_not_retried(self):
        message = self.failure(TimeoutError(), "POST")
        self.assertIn("reconcile pending orders before retrying", message)

    def test_non_json_error_is_sanitized(self):
        message = self.failure(ValueError("private-secret"))
        self.assertIn("not valid JSON", message)
        self.assertNotIn("private-secret", message)

    def test_malformed_json_structure_rejected(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, *args): return b'[]'
        with patch("bybit_bot.urlopen", return_value=Response()):
            with self.assertRaisesRegex(BotError, "unexpected Bybit response format"):
                Bybit("paper").sync_time()


class ResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c=load_config(ROOT/"config.json");cls.rows=demo_rows()
        cls.model,cls.report=train(cls.rows,{"source":"SYNTHETIC DEMO"},cls.c)

    def test_future_prices_do_not_change_past_features(self):
        full,_=features_and_signals(self.rows,self.c)
        prefix,_=features_and_signals(self.rows[:1000],self.c)
        self.assertEqual(full[999],prefix[999])

    def test_training_labels_end_before_validation(self):
        split=self.report["split"]
        self.assertGreater(split["validation_start"]-split["train_end"],self.c["max_hold_candles"])
        self.assertGreater(split["test_start"]-split["validation_end"],self.c["max_hold_candles"])

    def test_synthetic_model_cannot_qualify_live(self):
        self.assertFalse(self.model["eligible_live"])
        with patch("research.Path.read_text",return_value=json.dumps(self.model)):
            with self.assertRaises(BotError):load_model(ROOT/"research/model.json",self.c,True)

    def test_model_config_mismatch_blocked(self):
        changed=dict(self.c);changed["stop_loss_fraction"]=D("0.03")
        with patch("research.Path.read_text",return_value=json.dumps(self.model)):
            with self.assertRaises(BotError):load_model(ROOT/"research/model.json",changed)

    def test_model_cannot_read_outside_research(self):
        with self.assertRaises(BotError):load_model(ROOT/".env",self.c)

    def test_probability_is_bounded(self):
        self.assertTrue(0<probability(self.model,[0]*6)<1)

    def test_costs_affect_replay_results(self):
        high=dict(self.c);high["fee_reserve_fraction"]=D("0.02")
        low=replay(self.rows,self.c)
        expensive=replay(self.rows,high)
        self.assertLess(expensive["net_pnl"],low["net_pnl"])


class SecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Stub:
            def status(self,mode):return {"mode":mode}
            def start(self,*args):self.started=True
            started=False
        cls.controller=Stub();cls.token="unit-test-session"
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),lambda *args:None)
        cls.port=cls.server.server_address[1]
        cls.server.RequestHandlerClass=make_handler(cls.controller,cls.token,cls.port)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.url=f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()

    def post(self,headers):
        req=Request(self.url+"/api/start",data=b'{"mode":"demo"}',method="POST",headers={"Content-Type":"application/json",**headers})
        return urlopen(req,timeout=3)

    def test_cross_site_control_request_blocked(self):
        with self.assertRaises(HTTPError) as e:self.post({"Origin":"https://attacker.example","X-Session-Token":self.token})
        self.assertEqual(e.exception.code,403)

    def test_missing_session_blocked(self):
        with self.assertRaises(HTTPError) as e:self.post({"Origin":self.url})
        self.assertEqual(e.exception.code,403)

    def test_dns_rebinding_host_blocked(self):
        req=Request(self.url+"/api/session",headers={"Host":"attacker.example"})
        with self.assertRaises(HTTPError) as e:urlopen(req,timeout=3)
        self.assertEqual(e.exception.code,403)

    def test_cross_site_session_fetch_blocked(self):
        req=Request(self.url+"/api/session",headers={"Sec-Fetch-Site":"cross-site"})
        with self.assertRaises(HTTPError) as e:urlopen(req,timeout=3)
        self.assertEqual(e.exception.code,403)

    def test_legitimate_control_request_accepted(self):
        with self.post({"Origin":self.url,"X-Session-Token":self.token}) as response:
            self.assertEqual(response.status,200)
        self.assertTrue(self.controller.started)

    def test_path_to_credentials_not_served(self):
        with self.assertRaises(HTTPError) as e:urlopen(self.url+"/.env",timeout=3)
        self.assertEqual(e.exception.code,404)

    def test_static_assets_ignore_windows_mime_associations(self):
        import mimetypes
        from unittest.mock import patch
        with patch.object(mimetypes, "guess_type", return_value=("text/plain", None)):
            for path, content_type in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css")):
                with self.subTest(path=path), urlopen(self.url+path, timeout=3) as response:
                    self.assertEqual(response.headers.get_content_type(), content_type)
                    self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                    self.assertTrue(response.read())


if __name__=="__main__":unittest.main()
