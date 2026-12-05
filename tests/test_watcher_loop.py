"""The running watcher must only adopt a database that was really refreshed."""

import contextlib
import io
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).parents[1] / "hydra-rpc"
NAMESPACE = {"__name__": "hydra_rpc_test_watcher_loop"}
exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), NAMESPACE)

OLD_INDEX = {"old.exe": ("1", "Old")}
NEW_INDEX = {"new.exe": ("2", "New")}


class Stop(BaseException):
    """Escapes the loop's `except Exception` once the fake clock runs out."""


class FakeClock:
    def __init__(self, run_for):
        self.now = 1000.0
        self.end = self.now + run_for

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.now > self.end:
            raise Stop

    def __getattr__(self, name):
        return getattr(time, name)


class WatcherDatabaseRefreshTests(unittest.TestCase):
    def test_empty_initial_index_uses_fast_retry(self):
        calls = []

        def fake_interval(_cfg, stale_fallback=False, empty=False, failures=0):
            calls.append((stale_fallback, empty, failures))
            return 60

        cfg = dict(NAMESPACE["DEFAULT_CONFIG"])
        args = NAMESPACE["parse_args"](["--dry-run"])
        with patch.dict(NAMESPACE, {
            "db_refresh_interval": fake_interval,
            "_DB_INFO": {"stale_fallback": False},
            "load_sessions": lambda: {},
        }):
            NAMESPACE["Watcher"](cfg, {}, args, "/tmp/discord-ipc")

        self.assertEqual(calls, [(False, True, 1)])

    def test_non_empty_initial_index_uses_normal_ttl(self):
        calls = []

        def fake_interval(_cfg, stale_fallback=False, empty=False, failures=0):
            calls.append((stale_fallback, empty, failures))
            return 604800

        cfg = dict(NAMESPACE["DEFAULT_CONFIG"])
        args = NAMESPACE["parse_args"](["--dry-run"])
        with patch.dict(NAMESPACE, {
            "db_refresh_interval": fake_interval,
            "_DB_INFO": {"stale_fallback": False},
            "load_sessions": lambda: {},
        }):
            NAMESPACE["Watcher"](cfg, {"old.exe": ("1", "Old")}, args, "/tmp/discord-ipc")

        self.assertEqual(calls, [(False, False, 0)])

    def test_request_stop_only_sets_the_flag(self):
        cfg = dict(NAMESPACE["DEFAULT_CONFIG"])
        args = NAMESPACE["parse_args"](["--dry-run"])
        closed = []
        with patch.dict(NAMESPACE, {
            "_DB_INFO": {"stale_fallback": False},
            "load_sessions": lambda: {},
        }):
            watcher = NAMESPACE["Watcher"](
                cfg, {"old.exe": ("1", "Old")}, args, "/tmp/discord-ipc"
            )
        with patch.dict(NAMESPACE, {
            "close_state": lambda state: closed.append(state),
            "save_sessions": lambda sessions: closed.append(sessions),
        }):
            watcher.request_stop()
        self.assertTrue(watcher.stop_requested)
        self.assertEqual(closed, [])

    def run_watcher(self, refresh_result):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        refresh_calls = []
        indexes_in_use = []

        def fake_refresh(_cfg, index):
            refresh_calls.append(index)
            return refresh_result

        def fake_choose_games(_exes, _active, _overrides, index, _cfg):
            indexes_in_use.append(index)
            return []

        overrides = {
            "time": FakeClock(run_for=150),
            "CONFIG_PATH": str(Path(directory.name) / "config.json"),
            "SESSION_CACHE": str(Path(directory.name) / "sessions.json"),
            "load_db": lambda _cfg: OLD_INDEX,
            "db_refresh_interval": lambda _cfg, _stale=None, **_kwargs: 100,
            "refresh_db_index": fake_refresh,
            "scan_processes": lambda *_args, **_kwargs: {},
            "choose_games": fake_choose_games,
        }
        saved = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
        output = io.StringIO()
        try:
            with patch.dict(NAMESPACE, overrides), contextlib.redirect_stdout(output):
                with self.assertRaises(Stop):
                    NAMESPACE["main"](["--dry-run"])
        finally:
            for number, handler in saved.items():
                signal.signal(number, handler)
        return refresh_calls, indexes_in_use, output.getvalue()

    def test_refreshed_database_replaces_the_index(self):
        calls, indexes, output = self.run_watcher(NEW_INDEX)
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0], OLD_INDEX)
        self.assertIs(indexes[0], OLD_INDEX)
        self.assertIs(indexes[-1], NEW_INDEX)
        self.assertIn("refreshed game database", output)

    def test_failed_refresh_keeps_the_index_and_says_so(self):
        calls, indexes, output = self.run_watcher(None)
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(index is OLD_INDEX for index in indexes))
        self.assertIn("database refresh failed", output)
        self.assertNotIn("refreshed game database", output)


if __name__ == "__main__":
    unittest.main()
