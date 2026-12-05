"""Edge-case tests for DB cache age diagnostics and stale fallback."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).parents[1] / "hydra-rpc"
NAMESPACE = {"__name__": "hydra_rpc_test_db_cache"}
exec(compile(SCRIPT.read_text(), str(SCRIPT), "exec"), NAMESPACE)

SAMPLE_DB = [
    {
        "id": "123",
        "name": "Game",
        "executables": [{"name": "Game.exe", "os": "win32"}],
    },
]

SAMPLE_INDEX = {
    "game.exe": [{"path": "game.exe", "id": "123", "name": "Game"}],
}


def make_cfg(**overrides):
    cfg = dict(NAMESPACE["DEFAULT_CONFIG"])
    cfg["db_url"] = "https://example.invalid/detectable"
    cfg["db_ttl_seconds"] = 7 * 24 * 3600
    cfg.update(overrides)
    return cfg


class DbCacheTests(unittest.TestCase):
    def test_fresh_cache_avoids_download(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps(SAMPLE_DB))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {
                    "download_db": lambda _url: (_ for _ in ()).throw(AssertionError("must not download")),
                }):
                    index = NAMESPACE["load_db"](make_cfg())
        self.assertEqual(index, SAMPLE_INDEX)

    def test_expired_cache_triggers_download(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps([]))
            old = time.time() - 8 * 24 * 3600
            os.utime(cache, (old, old))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {"download_db": lambda _url: SAMPLE_DB}):
                    index = NAMESPACE["load_db"](make_cfg())
        self.assertEqual(index, SAMPLE_INDEX)

    def test_download_failure_uses_stale_cache(self):
        import urllib.error

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps(SAMPLE_DB))
            old = time.time() - 8 * 24 * 3600
            os.utime(cache, (old, old))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {
                    "download_db": lambda _url: (_ for _ in ()).throw(
                        urllib.error.URLError("offline")),
                }):
                    index = NAMESPACE["load_db"](make_cfg())
                    # NOTE: capture inside the block — patch.dict restores the
                    # whole namespace dict on exit, discarding global rebinding.
                    stale = NAMESPACE["_DB_INFO"]["stale_fallback"]
        self.assertEqual(index, SAMPLE_INDEX)
        self.assertTrue(stale)

    def test_corrupt_stale_cache_does_not_crash(self):
        import urllib.error

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text("{not json")
            old = time.time() - 8 * 24 * 3600
            os.utime(cache, (old, old))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {
                    "download_db": lambda _url: (_ for _ in ()).throw(
                        urllib.error.URLError("offline")),
                }):
                    index = NAMESPACE["load_db"](make_cfg())
        self.assertEqual(index, {})

    def test_malformed_download_does_not_replace_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps(SAMPLE_DB))
            old = time.time() - 8 * 24 * 3600
            os.utime(cache, (old, old))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {"download_db": lambda _url: [1, 2, 3]}):
                    index = NAMESPACE["load_db"](make_cfg())
            cached_after = json.loads(cache.read_text())
        self.assertEqual(index, SAMPLE_INDEX)
        self.assertEqual(cached_after, SAMPLE_DB)

    def test_empty_download_does_not_replace_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps(SAMPLE_DB))
            old = time.time() - 8 * 24 * 3600
            os.utime(cache, (old, old))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {"download_db": lambda _url: []}):
                    index = NAMESPACE["load_db"](make_cfg())
                    stale = NAMESPACE["_DB_INFO"]["stale_fallback"]
            cached_after = json.loads(cache.read_text())
        self.assertEqual(index, SAMPLE_INDEX)
        self.assertEqual(cached_after, SAMPLE_DB)
        self.assertTrue(stale)

    def test_empty_fresh_cache_is_refetched(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps([]))
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {"download_db": lambda _url: SAMPLE_DB}):
                    index = NAMESPACE["load_db"](make_cfg())
            cached_after = json.loads(cache.read_text())
        self.assertEqual(index, SAMPLE_INDEX)
        self.assertEqual(cached_after, SAMPLE_DB)

    def test_db_refresh_interval_floor_and_stale_retry(self):
        interval = NAMESPACE["db_refresh_interval"]
        self.assertEqual(interval(make_cfg()), 7 * 24 * 3600)
        self.assertEqual(
            interval(make_cfg(db_ttl_seconds=0)),
            NAMESPACE["DB_REFRESH_MIN_SECONDS"],
        )
        self.assertEqual(
            interval(make_cfg(), stale_fallback=True),
            NAMESPACE["DB_REFRESH_MIN_SECONDS"],
        )

    def test_empty_database_retries_with_bounded_backoff(self):
        interval = NAMESPACE["db_refresh_interval"]
        self.assertEqual(
            interval(make_cfg(), empty=True, failures=1),
            NAMESPACE["DB_EMPTY_RETRY_INITIAL_SECONDS"],
        )
        self.assertEqual(
            interval(make_cfg(), empty=True, failures=2),
            2 * NAMESPACE["DB_EMPTY_RETRY_INITIAL_SECONDS"],
        )
        self.assertEqual(
            interval(make_cfg(), empty=True, failures=100),
            NAMESPACE["DB_EMPTY_RETRY_MAX_SECONDS"],
        )

    def _refresh(self, download, cache_age_days=8):
        """Run refresh_db_index() against an aged cache holding SAMPLE_DB."""
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            cache.write_text(json.dumps(SAMPLE_DB))
            old = time.time() - cache_age_days * 24 * 3600
            os.utime(cache, (old, old))
            current = NAMESPACE["build_index"](SAMPLE_DB)
            with patch.dict(NAMESPACE, {"DB_CACHE": str(cache), "CACHE_DIR": directory}):
                with patch.dict(NAMESPACE, {"download_db": download}):
                    refreshed = NAMESPACE["refresh_db_index"](make_cfg(), current)
            return refreshed, json.loads(cache.read_text())

    def test_refresh_returns_the_new_index_after_a_successful_download(self):
        new_db = [
            {
                "id": "456",
                "name": "Other",
                "executables": [{"name": "Other.exe", "os": "win32"}],
            }
        ]
        refreshed, cached = self._refresh(lambda _url: new_db)
        self.assertEqual(
            refreshed,
            {"other.exe": [{"path": "other.exe", "id": "456", "name": "Other"}]},
        )
        self.assertEqual(cached, new_db)

    def test_failed_refresh_keeps_the_current_index(self):
        # load_db() falls back to the stale cache and returns a non-empty index
        # in this case; that must not be reported as a refresh.
        import urllib.error

        def offline(_url):
            raise urllib.error.URLError("offline")

        refreshed, cached = self._refresh(offline)
        self.assertIsNone(refreshed)
        self.assertEqual(cached, SAMPLE_DB)

    def test_empty_download_does_not_count_as_a_refresh(self):
        refreshed, cached = self._refresh(lambda _url: [])
        self.assertIsNone(refreshed)
        self.assertEqual(cached, SAMPLE_DB)

    def test_cache_refreshed_elsewhere_is_picked_up(self):
        # e.g. --validate-config downloaded a new database while we were running.
        refreshed, _cached = self._refresh(
            lambda _url: (_ for _ in ()).throw(AssertionError("must not download")),
            cache_age_days=1,
        )
        self.assertEqual(refreshed, SAMPLE_INDEX)

    def test_cache_files_are_owner_only(self):
        import stat

        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory) / "detectable.json"
            session = Path(directory) / "sessions.json"
            with patch.dict(NAMESPACE, {
                "DB_CACHE": str(cache),
                "SESSION_CACHE": str(session),
                "CACHE_DIR": directory,
            }):
                with patch.dict(NAMESPACE, {"download_db": lambda _url: SAMPLE_DB}):
                    NAMESPACE["load_db"](make_cfg())
                NAMESPACE["save_sessions"]({
                    "boot:1:1:game.exe": {
                        "start_ms": int(time.time() * 1000),
                        "pid": 1,
                        "start_tick": 1,
                        "boot_id": "boot",
                    },
                })
            self.assertEqual(stat.S_IMODE(cache.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(session.stat().st_mode), 0o600)

    def test_oversized_download_rejected(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n=-1):
                return b"x" * 10

        with patch.dict(NAMESPACE, {"MAX_DB_BYTES": 5}):
            with patch.object(
                NAMESPACE["urllib"].request, "urlopen", return_value=Response()
            ):
                with self.assertRaises(ValueError):
                    NAMESPACE["download_db"]("https://example.invalid/db")

    def test_format_age(self):
        fmt = NAMESPACE["format_age"]
        self.assertEqual(fmt(5), "5s")
        self.assertEqual(fmt(90), "1m")
        self.assertEqual(fmt(7200), "2h")
        self.assertEqual(fmt(3 * 24 * 3600), "3d")

    def test_prune_sessions_with_mixed_types_and_over_cap(self):
        # Regression: sort key must not compare str/int when a legacy or
        # hand-edited cache mixes types and exceeds MAX_SESSION_ENTRIES.
        now_ms = 1_700_000_000_000
        sessions = {
            f"boot:{i}:{i}:a{i}.exe": {
                "start_ms": now_ms - 1000,
                "pid": i,
                "start_tick": i,
                "boot_id": "boot",
            }
            for i in range(300)
        }
        sessions["boot:9:9:str.exe"] = {
            "start_ms": str(now_ms - 500),
            "pid": 9,
            "start_tick": 9,
            "boot_id": "boot",
        }
        pruned = NAMESPACE["prune_sessions"](sessions, now_ms)
        self.assertEqual(len(pruned), NAMESPACE["MAX_SESSION_ENTRIES"])
        self.assertIn("boot:9:9:str.exe", pruned)

    def test_session_keys_disambiguate_boot_and_process_identity(self):
        with patch.dict(NAMESPACE, {"get_boot_id": lambda: "boot-a"}):
            key = NAMESPACE["session_key"]("game.exe", 42, 99)
            self.assertEqual(key, "boot-a:42:99:game.exe")
            self.assertNotEqual(
                NAMESPACE["session_key"]("game.exe", 43, 99), key
            )
            self.assertNotEqual(
                NAMESPACE["session_key"]("game.exe", 42, 100), key
            )
        with patch.dict(NAMESPACE, {"get_boot_id": lambda: "boot-b"}):
            self.assertNotEqual(
                NAMESPACE["session_key"]("game.exe", 42, 99), key
            )

    def test_prune_sessions_drops_records_without_boot_id(self):
        now_ms = 1_700_000_000_000
        sessions = {
            "legacy.exe": {"start_ms": now_ms, "pid": 1, "start_tick": 1},
        }
        self.assertEqual(NAMESPACE["prune_sessions"](sessions, now_ms), {})

    def test_max_activities_limits_reported_games(self):
        cfg = make_cfg(max_activities=1)
        cfg["blocklist_ids"] = set()
        cfg["blocklist_names"] = set()
        cfg["rich_activity"] = {}
        exes = {
            "alpha.exe": {"pid": 10, "path": "Alpha.exe", "sources": set()},
            "beta.exe": {"pid": 20, "path": "Beta.exe", "sources": set()},
        }
        index = {"alpha.exe": ("1", "Alpha"), "beta.exe": ("2", "Beta")}
        games = NAMESPACE["choose_games"](exes, [], {}, index, cfg)
        self.assertEqual(len(games), 1)
        cfg["max_activities"] = 0
        self.assertEqual(len(NAMESPACE["choose_games"](exes, [], {}, index, cfg)), 2)


if __name__ == "__main__":
    unittest.main()
