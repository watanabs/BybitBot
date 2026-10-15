"""Private Serve access must retain account and cross-site control checks."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading
import unittest

from bybit_bot import BotError
from dashboard import make_handler, validate_remote_access


class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Stub:
            started = 0
            def start(self, *args):
                self.started += 1
            def status(self, mode):
                return {"mode": mode}
        cls.controller = Stub()
        cls.origin = "https://pc.example-tail.ts.net"
        cls.remote = {"origin": cls.origin, "owner_login": "owner@example.com"}
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), lambda *args: None)
        cls.port = cls.server.server_address[1]
        cls.server.RequestHandlerClass = make_handler(cls.controller, "test-token", cls.port, cls.remote)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, method="GET", path="/api/session", headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        conn.putrequest(method, path, skip_host=True)
        pairs = headers if headers is not None else self.owner_headers()
        for key, value in pairs:
            conn.putheader(key, value)
        body = b'{"mode":"demo"}' if method == "POST" else b""
        if body:
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        res = conn.getresponse()
        result = (res.status, json.loads(res.read()))
        conn.close()
        return result

    def owner_headers(self):
        return [("Host", "pc.example-tail.ts.net"), ("Tailscale-User-Login", "owner@example.com")]

    def test_owner_can_read_and_control(self):
        self.assertEqual(self.request(), (200, {"token": "test-token"}))
        before = self.controller.started
        headers = self.owner_headers() + [("Origin", self.origin), ("X-Session-Token", "test-token")]
        self.assertEqual(self.request("POST", "/api/start", headers)[0], 200)
        self.assertEqual(self.controller.started, before + 1)

    def test_missing_other_or_duplicate_identity_blocked(self):
        for headers in ([('Host', 'pc.example-tail.ts.net')],
                        [('Host', 'pc.example-tail.ts.net'), ('Tailscale-User-Login', 'other@example.com')],
                        self.owner_headers() + [('Tailscale-User-Login', 'owner@example.com')]):
            with self.subTest(headers=headers):
                self.assertEqual(self.request(headers=headers)[0], 403)

    def test_wrong_host_or_duplicate_host_blocked(self):
        for host in ("attacker.example", "other.example-tail.ts.net", f"127.0.0.1:{self.port}"):
            self.assertEqual(self.request(headers=[('Host', host), ('Tailscale-User-Login', 'owner@example.com')])[0], 403)
        self.assertEqual(self.request(headers=self.owner_headers() + [('Host', 'attacker.example')])[0], 403)

    def test_remote_control_requires_matching_origin_and_session(self):
        before = self.controller.started
        for extra in ([], [('Origin', self.origin)],
                      [('Origin', f'http://127.0.0.1:{self.port}'), ('X-Session-Token', 'test-token')],
                      [('Origin', 'https://attacker.example'), ('X-Session-Token', 'test-token')],
                      [('Origin', self.origin), ('X-Session-Token', 'wrong')],
                      [('Origin', self.origin), ('Origin', self.origin), ('X-Session-Token', 'test-token')]):
            self.assertEqual(self.request('POST', '/api/start', self.owner_headers() + extra)[0], 403)
        self.assertEqual(self.controller.started, before)

    def test_cross_site_session_and_credentials_blocked(self):
        self.assertEqual(self.request(headers=self.owner_headers() + [('Sec-Fetch-Site', 'cross-site')])[0], 403)
        self.assertEqual(self.request(path='/.env')[0], 404)
        self.assertEqual(self.request(path='/runtime/remote-access.json')[0], 404)

    def test_local_access_still_works(self):
        self.assertEqual(self.request(headers=[('Host', f'127.0.0.1:{self.port}')])[0], 200)

    def test_invalid_config_fails_closed(self):
        for origin in ('http://pc.example-tail.ts.net', 'https://attacker.example', self.origin + '/path',
                       self.origin + ':443', 'https://owner@pc.example-tail.ts.net'):
            with self.assertRaises(BotError):
                validate_remote_access({**self.remote, 'origin': origin})
        for owner in ('', ' ', 'owner\r\ninjected'):
            with self.assertRaises(BotError):
                validate_remote_access({**self.remote, 'owner_login': owner})


if __name__ == '__main__':
    unittest.main()
