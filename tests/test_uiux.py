"""Context checks use fake processes and temporary journals only."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from bybit_bot import BotError, D, Store
from dashboard import Controller

class ControlContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_patch = patch('dashboard.ROOT', Path(self.tmp.name))
        self.root_patch.start()
        self.c = Controller()
        self.c.process = Mock()
        self.c.process.poll.return_value = None
        self.c.mode = 'paper'

    def tearDown(self):
        self.root_patch.stop()
        self.tmp.cleanup()

    def test_mismatched_missing_and_stopped_context_has_no_mutation(self):
        for action in ('pause','resume','stop','flatten'):
            for mode in (None,'demo','live','invalid'):
                with self.subTest(action=action, mode=mode), self.assertRaises(BotError):
                    self.c.control(action, mode, 'SELL')
            self.assertFalse((self.c.runtime/'STOP').exists())
            self.assertFalse((self.c.runtime/'FLATTEN').exists())
            self.c.process.send_signal.assert_not_called()
        self.c.process.poll.return_value = 0
        with self.assertRaises(BotError): self.c.control('pause','paper')
        self.assertFalse((self.c.runtime/'STOP').exists())

    def test_mode_check_and_mutation_share_controller_lock(self):
        entered = threading.Event()
        def stale_request():
            entered.set()
            try: self.c.control('pause','paper')
            except BotError: pass
        with self.c.lock:
            thread = threading.Thread(target=stale_request)
            thread.start(); self.assertTrue(entered.wait(1))
            self.c.mode = 'live'
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertFalse((self.c.runtime/'STOP').exists())

    def test_pause_resume_stop_and_live_sell_ack(self):
        self.c.control('pause','paper')
        self.assertTrue((self.c.runtime/'STOP').exists())
        self.c.control('resume','paper')
        self.assertFalse((self.c.runtime/'STOP').exists())
        self.c.control('stop','paper')
        self.c.process.send_signal.assert_called_once()
        self.c.mode = 'live'
        for word in ('', 'sell', 'SELL '):
            with self.assertRaises(BotError): self.c.control('flatten','live',word)
        self.assertFalse((self.c.runtime/'FLATTEN').exists())
        self.c.control('flatten','live','SELL')
        self.assertTrue((self.c.runtime/'STOP').exists())
        self.assertTrue((self.c.runtime/'FLATTEN').exists())

    def test_eligibility_checks_other_modes_without_writing(self):
        self.c.process = None
        self.assertTrue(self.c.edit_eligibility()['allowed'])
        path = self.c.runtime/'live-BTCUSDT.sqlite3'
        store = Store(path,'fixture',D(100))
        store.s.update(dust_qty='0.000001', pending={'id':'fixture'})
        store.save('fixture',{}); store.db.close()
        before = path.read_bytes()
        result = self.c.edit_eligibility()
        self.assertFalse(result['allowed'])
        self.assertIn('dust, pending order',result['reasons'][0])
        self.assertEqual(path.read_bytes(),before)
        self.assertFalse((self.c.runtime/'bot.lock').exists())

if __name__ == '__main__': unittest.main()
