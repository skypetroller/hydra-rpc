# hydra-rpc source module: main (bundled into ./hydra-rpc by build.py)
_INSTANCE_LOCK_FD = None


def release_instance_lock():
    global _INSTANCE_LOCK_FD
    if _INSTANCE_LOCK_FD is not None:
        try:
            os.close(_INSTANCE_LOCK_FD)
        except OSError:
            pass
        _INSTANCE_LOCK_FD = None


def game_restarted(state, game, current_tick):
    """True when the same executable now belongs to a different process."""
    if state is None:
        return False
    return state.get("pid") != game["pid"] or (
        current_tick is not None and state.get("start_tick") != current_tick
    )


def acquire_instance_lock(path=None):
    """Take the watcher's single-instance lock; False if another owns it."""
    global _INSTANCE_LOCK_FD
    path = path or LOCK_PATH
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        # An unwritable cache dir should not stop presence reporting.
        log(f"could not open instance lock '{path}': {e}", "warning")
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        holder = ""
        try:
            holder = os.pread(fd, 32, 0).decode("ascii", "ignore").strip()
        except OSError:
            pass
        os.close(fd)
        suffix = f" (pid {holder})" if holder else ""
        log(f"another hydra-rpc instance is already running{suffix}; exiting")
        return False
    try:
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
    except OSError:
        pass
    _INSTANCE_LOCK_FD = fd
    return True


class Watcher:
    """Owns the long-running scan/IPC loop and all of its mutable state."""

    def __init__(self, cfg, index, args, base):
        self.cfg = cfg
        self.index = index
        self.args = args
        self.base = base
        self.sessions = load_sessions()
        self.states = {}
        self.sessions_dirty = False
        self.dry_signature = None
        self.seen_unknown = set()
        self.stop_requested = False
        self.db_failures = 0 if index else 1
        self.next_db_refresh = time.monotonic() + db_refresh_interval(
            cfg,
            stale_fallback=_DB_INFO.get("stale_fallback", False),
            empty=not index,
            failures=self.db_failures,
        )
        self.next_scan = 0.0

    def request_stop(self, *_args):
        # Signal handlers only flip this flag; run() performs cleanup at a
        # safe point so a signal cannot interrupt an IPC write or cache save.
        self.stop_requested = True

    def install_signal_handlers(self):
        signal.signal(signal.SIGTERM, self.request_stop)
        signal.signal(signal.SIGINT, self.request_stop)

    def sleep_until(self, deadline):
        # PEP 475 restarts an interrupted sleep, so use short slices to notice
        # a stop request promptly even with a long poll interval.
        while not self.stop_requested:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, 0.5))

    def refresh_database(self):
        refreshed = refresh_db_index(self.cfg, self.index)
        if refreshed is not None:
            self.index = refreshed
            self.db_failures = 0
            log(
                f"refreshed game database: {len(self.index)} executable "
                f"mappings"
            )
        else:
            if not self.index:
                self.db_failures += 1
            log(
                "database refresh failed; keeping the current database",
                "warning",
            )
        self.next_db_refresh = time.monotonic() + db_refresh_interval(
            self.cfg,
            stale_fallback=_DB_INFO.get("stale_fallback", False),
            empty=not self.index,
            failures=self.db_failures,
        )

    def log_unknown(self, exes):
        for exe in sorted(exes):
            if exe in self.seen_unknown:
                continue
            info = exes[exe]
            if isinstance(info, dict) and info.get("kind") == "emulator":
                configured = bool(emulator_application_id(exe, info, self.cfg))
                message = (
                    f"emulator '{info['emulator']}' detected '{info['rom_name']}' "
                    f"but has no Discord application ID; configure "
                    f"emulator_application_ids.{info['emulator']}"
                )
            else:
                path = info.get("path") if isinstance(info, dict) else None
                configured = bool(
                    self.cfg["overrides"].get(exe)
                    or lookup_game(self.index, exe, path)
                )
                message = (
                    f"unrecognized executable '{exe}' "
                    f"(add an override in {CONFIG_PATH})"
                )
            if not configured:
                self.seen_unknown.add(exe)
                log(message, "warning")

    def report_dry_run(self, games, exes):
        signature = tuple(
            (game["exe"], game["display_name"]) for game in games
        )
        if signature == self.dry_signature:
            return
        if games:
            for game in games:
                sources = ""
                info = exes.get(game["exe"], {})
                if isinstance(info, dict) and info.get("sources"):
                    sources = f" sources={','.join(sorted(info['sources']))}"
                log(
                    f"dry-run: detected game: {game['display_name']} "
                    f"({game['exe']}) pid={game['pid']} "
                    f"app_id={game['app_id']}{sources} (would report)"
                )
        else:
            log("dry-run: no supported games detected")
            for exe in sorted(exes):
                reason, app_id = describe_unmatched(
                    exe, exes[exe], self.cfg["overrides"], self.index, self.cfg
                )
                suffix = f" app_id={app_id}" if app_id else ""
                log(f"dry-run: skipped '{exe}': {reason}{suffix}")
        self.dry_signature = signature

    def close_exited(self, selected):
        for exe in list(self.states):
            if exe in selected:
                continue
            state = self.states.pop(exe)
            log(f"game exited: {state['display_name']}; clearing presence")
            close_state(state)
            if self.sessions.pop(state.get("session_key", ""), None) is not None:
                self.sessions_dirty = True

    def start_state(self, exe, game, current_tick):
        boot = get_boot_id()
        key = session_key(exe, game["pid"], current_tick, boot)
        start_ms = session_start(self.sessions, game, current_tick, boot)
        record = {
            "start_ms": start_ms,
            "pid": game["pid"],
            "start_tick": current_tick,
            "boot_id": boot,
        }
        previous_session = self.sessions.get(key)
        self.sessions[key] = record
        self.sessions_dirty |= previous_session != record
        return {
            **game,
            "start_ms": start_ms,
            "start_tick": current_tick,
            "session_key": key,
            "client": RPCClient(
                self.base,
                self.cfg.get("socket_path", ""),
                self.cfg["max_socket_attempts"],
            ),
            "last_activity_sent": None,
            "last_activity_payload": None,
            "connection_failures": 0,
            "next_connection_attempt": 0.0,
        }

    def update_presence(self, selected, exes):
        self.close_exited(selected)
        for exe, game in selected.items():
            current_tick = get_process_start_tick(game["pid"])
            state = self.states.get(exe)
            if game_restarted(state, game, current_tick):
                # The same executable relaunched between polls: do not keep
                # the old session's elapsed time or presence payload.
                log(
                    f"game restarted: {state['display_name']} ({exe}); "
                    f"resetting presence"
                )
                close_state(self.states.pop(exe))
                self.sessions.pop(state.get("session_key", ""), None)
                state = None
            if state is None:
                state = self.start_state(exe, game, current_tick)
                self.states[exe] = state
                log(
                    f"detected game: {game['display_name']} ({exe}) "
                    f"app_id={game['app_id']}"
                )
            else:
                metadata_changed = any(
                    state[key] != game[key]
                    for key in ("app_id", "display_name", "activity")
                )
                state.update(game)
                if metadata_changed:
                    state["client"].close()
                    state["last_activity_sent"] = None
                    state["last_activity_payload"] = None
                    state["connection_failures"] = 0
                    state["next_connection_attempt"] = 0.0
            self.send_activity(state)

    def send_activity(self, state):
        now = time.monotonic()
        if state["client"].sock is None:
            if now < state["next_connection_attempt"]:
                return
            try:
                state["client"].connect(state["app_id"])
            except (OSError, ValueError) as e:
                state["connection_failures"] += 1
                delay = retry_delay(state["connection_failures"])
                state["next_connection_attempt"] = time.monotonic() + delay
                target = (
                    state["client"].path
                    or f"{self.base}-0..{self.cfg['max_socket_attempts'] - 1}"
                )
                log(
                    f"could not connect to arRPC at {target} ({e}); "
                    f"retrying in {delay}s",
                    "warning",
                )
                return
            state["connection_failures"] = 0
            state["next_connection_attempt"] = 0.0
            state["last_activity_sent"] = None
            state["last_activity_payload"] = None

        now = time.monotonic()
        if not activity_due(
            state["last_activity_sent"],
            now,
            self.cfg["activity_refresh_seconds"],
        ):
            return
        activity = dict(state["activity"])
        activity["timestamps"] = {"start": state["start_ms"]}
        if not should_send_activity(
            state.get("last_activity_payload"),
            activity,
            self.cfg["refresh_unchanged_activities"],
        ):
            # Payload unchanged and periodic resends disabled: verify the
            # connection with a tiny ping instead of a full activity resend.
            if state["client"].ping():
                state["last_activity_sent"] = now
            else:
                log("arRPC connection lost, will reconnect", "warning")
                state["client"].close()
                state["last_activity_payload"] = None
                state["connection_failures"] += 1
                delay = retry_delay(state["connection_failures"])
                state["next_connection_attempt"] = time.monotonic() + delay
            return
        try:
            state["client"].send(
                "SET_ACTIVITY",
                {"activity": activity, "pid": state["pid"]},
            )
            state["last_activity_sent"] = now
            state["last_activity_payload"] = activity
        except (OSError, ValueError):
            log("arRPC connection lost, will reconnect", "warning")
            state["client"].close()
            state["connection_failures"] += 1
            delay = retry_delay(state["connection_failures"])
            state["next_connection_attempt"] = time.monotonic() + delay

    def run(self):
        # Deadline-based scheduling: scans that overrun (e.g. slow IPC) shift
        # the next deadline instead of stacking sleeps.
        while not self.stop_requested:
            try:
                now = time.monotonic()
                if now < self.next_scan:
                    self.sleep_until(self.next_scan)
                    if self.stop_requested:
                        break
                if time.monotonic() >= self.next_db_refresh:
                    self.refresh_database()
                scan_start = time.monotonic()
                stats = {}
                exes = scan_processes(
                    self.cfg["blocklist"],
                    self.cfg["hydra_markers"],
                    self.cfg["emulators_enabled"],
                    self.cfg["hydra_only"],
                    stats,
                )
                scan_ms = (time.monotonic() - scan_start) * 1000
                if log_enabled("debug"):
                    log(
                        f"scan: {stats.get('processes', 0)} procs, "
                        f"{stats.get('cmdlines', 0)} cmdlines, "
                        f"{stats.get('environ_reads', 0)} environs, "
                        f"{stats.get('environ_cache_hits', 0)} cache hits, "
                        f"{stats.get('emulator_candidates', 0)} emu candidates, "
                        f"{stats.get('wine_hits', 0)} wine + "
                        f"{stats.get('emulator_hits', 0)} emu hits "
                        f"in {scan_ms:.1f}ms",
                        "debug",
                    )
                if self.stop_requested:
                    break
                self.log_unknown(exes)
                games = choose_games(
                    exes,
                    self.states.keys(),
                    self.cfg["overrides"],
                    self.index,
                    self.cfg,
                )
                if self.args.dry_run:
                    self.report_dry_run(games, exes)
                    self.next_scan = scan_start + self.cfg["poll_seconds"]
                    continue
                selected = {game["exe"]: game for game in games}
                self.update_presence(selected, exes)
                if self.sessions_dirty:
                    save_sessions(self.sessions)
                    self.sessions_dirty = False
                self.next_scan = scan_start + self.cfg["poll_seconds"]
            except Exception as e:
                log(f"unexpected error: {e}", "error")
                self.next_scan = time.monotonic() + self.cfg["poll_seconds"]

    def close(self):
        log("shutting down")
        for state in self.states.values():
            close_state(state)
        self.states.clear()
        save_sessions(self.sessions)
        release_instance_lock()
        close_logging()


def main(argv=None):
    args = parse_args(argv)
    if args.check_update:
        return update_script()
    if args.update:
        return update_script(install=True)
    global LOG_TO_STDERR
    if getattr(args, "json", False) and getattr(args, "status", False):
        LOG_TO_STDERR = True
    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 1
    configure_logging(cfg)
    ensure_config(cfg)

    if args.json and not args.status:
        print("--json requires --status", file=sys.stderr)
        close_logging()
        return 2

    # Only the real watcher is exclusive; diagnostics and --dry-run must remain
    # usable while it is running.
    if not (args.validate_config or args.status or args.dry_run):
        if not acquire_instance_lock():
            close_logging()
            return 0

    index = load_db(cfg)
    if not index:
        log("no detectable database available; games will need overrides", "error")
    log(f"loaded {len(index)} executable mappings")

    if args.validate_config:
        valid = validate_config(cfg, index)
        close_logging()
        return 0 if valid else 1

    if args.status:
        print_status(cfg, index, as_json=args.json)
        close_logging()
        return 0

    base = runtime_dir(cfg) + "/discord-ipc"
    watcher = Watcher(cfg, index, args, base)
    watcher.install_signal_handlers()
    try:
        watcher.run()
    finally:
        watcher.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
