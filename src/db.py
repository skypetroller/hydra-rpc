# hydra-rpc source module: db (bundled into ./hydra-rpc by build.py)
def download_db(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": f"hydra-rpc/{SCRIPT_VERSION}"}
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        payload = r.read(MAX_DB_BYTES + 1)
    if len(payload) > MAX_DB_BYTES:
        raise ValueError(f"database response exceeds {MAX_DB_BYTES} bytes")
    return json.loads(payload.decode("utf-8"))


def validate_db(db):
    """Reject JSON-valid responses that do not have the expected shape."""
    if not isinstance(db, list):
        raise ValueError("expected a JSON list of games")
    if not db:
        # Discord's endpoint is never legitimately empty. Accepting [] would
        # replace a good cache and silently disable detection for a whole TTL.
        raise ValueError("expected at least one game")
    for game in db:
        if not isinstance(game, dict):
            raise ValueError("expected game objects")
        executables = game.get("executables", [])
        if not isinstance(executables, list):
            raise ValueError("expected an executable list per game")
        for executable in executables:
            if not isinstance(executable, dict):
                raise ValueError("expected executable objects")
    return db


def _write_private_json(path, data, **json_kwargs):
    """Atomically write JSON with owner-only permissions."""
    os.makedirs(CACHE_DIR, mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, **json_kwargs)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# Metadata about the last load_db() call, used by build_status_report().
_DB_INFO = {"cached_at": None, "fresh": None, "stale_fallback": False}


def format_age(seconds):
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError):
        return "unknown age"
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    return f"{hours // 24}d"


def normalise_exe_path(name):
    """Normalise a Windows executable path for case-insensitive suffix matching."""
    path = str(name).replace("\\", "/").strip().lstrip(">").strip().casefold()
    return re.sub(r"/+", "/", path)


def build_index(db):
    """Map executable basenames to every win32 game that claims them.

    Discord's database contains many duplicate basenames (hundreds of games
    ship ``game.exe``). Keeping only the first entry silently reported the
    wrong game, so store a list and resolve it with the process path later.
    """
    index = {}
    for game in db:
        gid = str(game.get("id", ""))
        gname = str(game.get("name", "Unknown Game"))
        for exe in game.get("executables", []):
            if exe.get("is_launcher"):
                continue
            # Native macOS/Linux entries never describe a Wine process.
            if exe.get("os") != "win32":
                continue
            name = exe.get("name", "")
            if not name:
                continue
            path = normalise_exe_path(name)
            base = path.rsplit("/", 1)[-1]
            if not base:
                continue
            entry = {"path": path, "id": gid, "name": gname}
            entries = index.setdefault(base, [])
            if entry not in entries:
                entries.append(entry)
    for entries in index.values():
        entries.sort(key=lambda entry: (entry["path"], entry["id"], entry["name"]))
    return index


def index_candidates(index, exe):
    """Return candidate mappings for a basename.

    The tuple form is accepted for compatibility with hand-built indexes in
    tests and callers; build_index() always produces lists of dicts.
    """
    value = index.get(exe)
    if not value:
        return []
    if isinstance(value, tuple) and len(value) == 2:
        return [{"path": "", "id": str(value[0]), "name": value[1]}]
    if isinstance(value, dict):
        return [value]
    return list(value)


def _path_suffix_score(scanned, candidate):
    """Number of matching trailing path components, or 0 for a mismatch."""
    scanned_parts = [part for part in normalise_exe_path(scanned).split("/") if part]
    candidate_parts = [part for part in normalise_exe_path(candidate).split("/") if part]
    if not scanned_parts or not candidate_parts:
        return 0
    if scanned_parts[-1] != candidate_parts[-1]:
        return 0
    score = 0
    for left, right in zip(reversed(scanned_parts), reversed(candidate_parts)):
        if left != right:
            break
        score += 1
    return score


def lookup_game(index, exe, path=None):
    """Resolve a basename to (app_id, game_name), or None when ambiguous.

    A basename shared by several games is disambiguated by the longest matching
    path suffix. If no candidate has a unique suffix, refusing the match is
    safer than reporting a random first entry.
    """
    candidates = index_candidates(index, exe)
    if not candidates:
        return None
    games = {(candidate["id"], candidate["name"]) for candidate in candidates}
    if len(games) == 1:
        return next(iter(games))
    if not path:
        return None
    best = None
    best_score = 0
    tied = False
    for candidate in candidates:
        score = _path_suffix_score(path, candidate.get("path", ""))
        if score > best_score:
            best = candidate
            best_score = score
            tied = False
        elif score == best_score and score > 0:
            if (candidate["id"], candidate["name"]) != (best["id"], best["name"]):
                tied = True
    if best is not None and not tied and best_score > 0:
        return (best["id"], best["name"])
    return None


def load_db(cfg):
    global _DB_INFO
    _DB_INFO = {"cached_at": None, "fresh": None, "stale_fallback": False}
    try:
        if os.path.exists(DB_CACHE):
            _DB_INFO["cached_at"] = int(os.path.getmtime(DB_CACHE))
    except OSError:
        pass

    if os.path.exists(DB_CACHE):
        try:
            os.chmod(DB_CACHE, 0o600)
        except OSError:
            pass
        try:
            age = time.time() - os.path.getmtime(DB_CACHE)
            if age < cfg["db_ttl_seconds"]:
                with open(DB_CACHE, "r") as f:
                    cached = validate_db(json.load(f))
                index = build_index(cached)
                log(f"using cached game database from {format_age(age)} ago", "debug")
                return index
        except Exception as e:
            log(f"failed to load cached db ({e})", "warning")

    try:
        log("downloading detectable applications database...")
        db = validate_db(download_db(cfg["db_url"]))
        # Build before persisting: a malformed but JSON-valid response must not
        # replace a good cache and then crash the watcher.
        index = build_index(db)
        _write_private_json(DB_CACHE, db)
        log(f"cached {len(db)} detectable applications")
        try:
            _DB_INFO["cached_at"] = int(os.path.getmtime(DB_CACHE))
        except OSError:
            pass
        _DB_INFO["fresh"] = True
        return index
    except Exception as e:
        if os.path.exists(DB_CACHE):
            try:
                stale_age = time.time() - os.path.getmtime(DB_CACHE)
            except OSError:
                stale_age = None
            age_text = format_age(stale_age) if stale_age is not None else "unknown age"
            log(
                f"could not refresh db ({e}); using stale cache from "
                f"{age_text} ago with limited detection",
                "warning",
            )
            try:
                with open(DB_CACHE, "r") as f:
                    cached = validate_db(json.load(f))
                index = build_index(cached)
                _DB_INFO["stale_fallback"] = True
                return index
            except Exception as stale_error:
                log(
                    f"stale db cache is unusable ({stale_error}); "
                    f"continuing without it",
                    "warning",
                )
        else:
            log(f"could not download db ({e}); no cache available", "error")

    return {}


def refresh_db_index(cfg, index):
    """Reload an expired database; return the new index, or None to keep `index`.

    load_db() falls back to the stale on-disk cache when the download fails and
    still returns a non-empty index, which a caller must not mistake for a
    refresh. A running watcher already holds a working index.
    """
    refreshed = load_db(cfg)
    if not refreshed or _DB_INFO["stale_fallback"]:
        return None
    return refreshed


def db_refresh_interval(cfg, stale_fallback=False, empty=False, failures=0):
    """Seconds until the next periodic database refresh.

    db_ttl_seconds controls cache freshness; the floor keeps a TTL of zero
    from downloading the multi-megabyte database on every poll. A stale
    fallback retries hourly instead of waiting for the full TTL. An empty
    index (no cache and no successful download) retries quickly with bounded
    exponential backoff so a first run can recover while offline.
    """
    if empty:
        try:
            failures = max(1, int(failures))
        except (TypeError, ValueError):
            failures = 1
        exponent = min(failures - 1, 16)
        return min(
            DB_EMPTY_RETRY_MAX_SECONDS,
            DB_EMPTY_RETRY_INITIAL_SECONDS * (2 ** exponent),
        )
    try:
        ttl = int(cfg.get("db_ttl_seconds", 0))
    except (TypeError, ValueError):
        ttl = 0
    interval = max(ttl, DB_REFRESH_MIN_SECONDS)
    if stale_fallback:
        interval = min(interval, DB_REFRESH_MIN_SECONDS)
    return interval


STALE_SESSION_MAX_AGE_MS = 7 * 24 * 3600 * 1000
MAX_SESSION_ENTRIES = 256


def prune_sessions(sessions, now_ms=None):
    # Drop malformed or ancient entries and cap the total count so the cache
    # file stays small even across crashes. Keeps the newest entries. Records
    # without a boot id predate the collision fix and cannot be matched safely.
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    valid = {}
    for exe, record in sessions.items():
        if not isinstance(record, dict):
            continue
        try:
            start_ms = int(record["start_ms"])
            int(record["pid"])
            int(record["start_tick"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not isinstance(record.get("boot_id"), str):
            continue
        if 0 < start_ms <= now_ms and now_ms - start_ms <= STALE_SESSION_MAX_AGE_MS:
            valid[exe] = record
    if len(valid) > MAX_SESSION_ENTRIES:
        # int() is safe here: every entry above passed int(record["start_ms"]).
        newest = sorted(
            valid, key=lambda exe: int(valid[exe]["start_ms"])
        )[-MAX_SESSION_ENTRIES:]
        valid = {exe: valid[exe] for exe in newest}
    return valid


def load_sessions():
    if not os.path.exists(SESSION_CACHE):
        return {}
    try:
        os.chmod(SESSION_CACHE, 0o600)
    except OSError:
        pass
    try:
        with open(SESSION_CACHE, "r") as f:
            sessions = json.load(f)
        if not isinstance(sessions, dict):
            return {}
    except (OSError, ValueError) as e:
        log(f"could not read session cache ({e})", "warning")
        return {}
    return prune_sessions(sessions)


def save_sessions(sessions):
    try:
        _write_private_json(
            SESSION_CACHE,
            prune_sessions(sessions),
            indent=2,
            sort_keys=True,
        )
    except OSError as e:
        log(f"could not save session cache ({e})", "warning")
