"""The machine-wide locks (locks.py)."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from knightly import locks
from knightly.http import Cancelled

HOLD = """
import sys, time
from knightly import locks
with locks.hold("t"):
    print("held", flush=True)
    time.sleep(float(sys.argv[1]))
"""


class LockTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        old = os.environ.get("KNIGHTLY_LOCK_DIR")
        os.environ["KNIGHTLY_LOCK_DIR"] = d.name
        self.addCleanup(
            lambda: os.environ.pop("KNIGHTLY_LOCK_DIR") if old is None else os.environ.update(KNIGHTLY_LOCK_DIR=old)
        )

    def other_process(self, seconds: float) -> subprocess.Popen:
        """Another process holding lock "t" for `seconds`; returns once it holds it."""
        core = Path(__file__).resolve().parents[1]
        env = {**os.environ, "PYTHONPATH": str(core)}
        p = subprocess.Popen([sys.executable, "-c", HOLD, str(seconds)], stdout=subprocess.PIPE, text=True, env=env)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    def test_shared_within_a_process(self):
        def inner():
            with locks.hold("t"):
                pass

        with locks.hold("t"):
            t = threading.Thread(target=inner)
            t.start()
            t.join(2)
            self.assertFalse(t.is_alive())  # another thread of this process doesn't wait
            self.assertTrue((self.dir / "t.holder.json").exists())  # and its release left the outer hold alone
        self.assertFalse((self.dir / "t.holder.json").exists())

    def test_waits_for_another_process(self):
        p = self.other_process(1.0)
        seen = []
        t0 = time.monotonic()
        with locks.hold("t", poll=0.05, on_wait=seen.append):
            waited = time.monotonic() - t0
        self.assertGreater(waited, 0.3)
        self.assertEqual(seen[0]["pid"], p.pid)

    def test_cancel_stops_the_wait(self):
        self.other_process(10.0)
        cancel = threading.Event()
        threading.Timer(0.2, cancel.set).start()
        with self.assertRaises(Cancelled), locks.hold("t", cancel=cancel, poll=0.05):
            pass

    def test_freed_when_the_holder_dies(self):
        p = self.other_process(30.0)
        p.kill()
        p.wait()
        t0 = time.monotonic()
        with locks.hold("t", poll=0.05):
            pass
        self.assertLess(time.monotonic() - t0, 2)


if __name__ == "__main__":
    unittest.main()
