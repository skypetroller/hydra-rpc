# Changelog

All notable changes to hydra-rpc are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

## [Unreleased]

## [1.2.6] - 2026-12-07

### Fixed

- Removed a duplicate `hashlib` import from the bundled script; runtime
  behavior is unchanged.

### Changed

- The updater accepts prerelease version suffixes such as `1.2.6-rc1` and
  compares them by their base `X.Y.Z` version. Release tags containing a `-`
  suffix are published as GitHub pre-releases, so `/releases/latest` keeps
  normal updaters on the newest stable release.
- Documented the legacy updater transition: installs running 1.2.4 or earlier
  still update through the committed files on `main`, then switch to the
  release-asset URLs. The bundle, checksum, and signature remain committed on
  `main` until that path is retired.

## [1.2.5] - 2026-11-29

### Fixed

- A first run that cannot download the game database now retries after about
  60 seconds with bounded exponential backoff (up to one hour) instead of
  waiting for the full `db_ttl_seconds` (seven days by default).
- A new config file contains only `config_version`; defaults are no longer
  frozen into the user's config. Built-in blocklist entries are additive, so
  new service executables reach existing configs.
- The executable index only accepts `win32` entries, keeps every game that
  shares a basename, and resolves duplicates by the longest matching path
  suffix. Ambiguous names are skipped (and reported by `--status`) instead of
  silently reporting the first game in the database.
- IPC now requires a `READY` handshake, checks `SET_ACTIVITY` acknowledgements
  (including the nonce), logs error acknowledgements, and answers server
  `PING` frames with `PONG` instead of timing out.
- `blocklist_names` also matches emulator profile and display names such as
  `RetroArch`, not only ROM titles.
- Session cache keys include the kernel boot id together with the PID and
  process start tick, so two instances that share an executable basename
  cannot reuse each other's elapsed time.
- Invalid `rich_activity` settings are reported by `--validate-config` instead
  of being accepted silently.
- The signal handler only sets a stop flag; `close_state()`, session saving,
  lock release, and logging shutdown run in the main loop's cleanup path.

### Changed

- The updater downloads `releases/latest/download/...` release assets instead
  of the mutable `main` branch, so the script, checksum, and signature always
  come from the same release.
- Ed25519 signing helpers moved out of the shipped script into
  `scripts/ed25519_sign.py`; the runtime only contains verification. The
  updater rejects small-order public keys.
- HTTP requests use a versioned User-Agent derived from `SCRIPT_VERSION`.
- The watcher loop lives in a `Watcher` class with a clear run/cleanup
  boundary.
- Added systemd hardening (`NoNewPrivileges=yes` and
  `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`), ruff linting, a Python
  3.11-3.14 CI matrix, and SHA-pinned GitHub Actions.

## [1.2.4] - 2026-11-14

### Added

- PS4 emulator support for shadPS4: detects the `shadps4`/`shadps4-sdl`
  executables and the `net.shadps4.shadPS4` Flatpak. Game paths passed with
  `--game`/`-g`, positional PKG/eboot paths, and PS4 title IDs such as
  `CUSA00900` are recognized. When the launcher passes
  `.../CUSA00900/eboot.bin`, the activity uses the title ID instead of
  `eboot` as the game name. Add `emulator_application_ids.shadps4` to report
  PS4 games to Discord.

## [1.2.3] - 2026-11-07

### Fixed

- AppImage builds keep their distribution filename in `argv[0]`
  (`RetroArch-Linux-x86_64.AppImage`), so emulator names are matched there
  again without re-enabling broad argument scanning.
- Direct wrapper scripts are still ignored; wrapper scripts are recognized
  only as `argv[1]` of a shell, `env`, `perl`, or Python interpreter.

### Changed

- Watcher database refresh now goes through `refresh_db_index()`, which returns
  `None` for an empty or stale-fallback result; the watcher keeps its current
  index and logs the warning. Added a watcher-loop regression test.

## [1.2.2] - 2026-11-07

### Fixed

- Emulator false positives: arguments are no longer scanned for emulator names
  in every process. Only Flatpak/bwrap wrappers may carry the emulator later in
  argv, and wrapper scripts are recognized only as `argv[1]` of a shell or
  Python interpreter. Commands such as `cp game.iso ~/pcsx2-games/`,
  `rsync ... ~/.config/PCSX2/`, and `7z x RetroArch.7z` no longer appear as
  running emulators.
- A failed periodic database refresh could be logged as successful because
  `load_db()` returns the stale cache. `refresh_db_index()` now keeps the
  running index and logs the failure when the result is empty or came from the
  stale fallback.

## [1.2.1] - 2026-11-06

### Added

- Running watchers refresh the detectable-applications database after its TTL
  expires, with a one-hour minimum between refresh attempts. A failed refresh
  keeps the current index instead of dropping detection.
- Signed checksum files now include a `version X.Y.Z` line. The updater checks
  it against the downloaded script and refuses updates older than the running
  version.

### Changed

- Config errors are fatal: an existing config that is unreadable, malformed, or
  not a JSON object now makes hydra-rpc exit with status 1 instead of silently
  falling back to defaults. A missing config still uses defaults.
- Process scanning only considers the watcher's own UID. A `.exe` argument must
  belong to a Wine/Proton/UMU process (loader in argv, `.exe` argv[0], or a
  Wine/Proton environment variable), so editors and other native apps opening
  an `.exe` are no longer reported as games.
- Emulator detection matches exact binary names or Flatpak app IDs instead of
  substrings. KDE's `dolphin` file manager is no longer mistaken for Dolphin
  emulator; wrapper names that contain `dolphin-emu` still match.
- `--exec=PATH`, `-exec=PATH`, `--rom=PATH`, and `-rom=PATH` are recognized
  when extracting emulator ROM paths.
- The update checker retries transient checksum/signature mismatches once, so a
  release that is briefly out of sync on the raw CDN does not fail the check.
- Bad activity templates fall back to the literal template and warn once
  instead of raising (which previously skipped every presence update).

### Fixed

- Empty detectable-applications responses (`[]`) are rejected as malformed, so
  they cannot replace a good cache and disable detection for a full TTL.
- Cache files (`detectable.json`, `sessions.json`) are written owner-only
  (`0600`), and existing cache files are tightened on load.
- `scripts/sign_artifact.py` imports only `src/ed25519.py` instead of executing
  the full bundle, and refuses signing keys readable by group or others.

## [1.2.0] - 2026-10-28

### Added

- Single-instance lock (`$XDG_CACHE_HOME/hydra-rpc/instance.lock`): a second
  watcher exits cleanly instead of fighting over Discord presence and the
  sessions cache. `--status`, `--validate-config`, and `--dry-run` do not take
  the lock, so diagnostics still work while the watcher runs.

### Changed

- Updates now require a valid Ed25519 signature; the previous checksum or
  syntax-only fallback for unsigned releases was removed, closing a downgrade
  path if the `.sig` asset is missing. Update source, checksum, signature, and
  database downloads are size-capped.
- The reported game is reset when the same executable relaunches with a new
  PID or process start tick between polls, instead of keeping the old session's
  elapsed time.
- The process-wide last-good arRPC socket path is scoped to its socket base and
  cleared when a full connection attempt fails, so it cannot consume candidate
  slots.

### Fixed

- `load_db` no longer crashes when the cached database is corrupt or when a
  JSON-valid download has the wrong shape; the index is built before the cache
  is replaced, and an unusable stale cache is skipped with a warning.
- Oversized IPC frames during connect, activity send, or shutdown are treated
  as a lost connection instead of escaping to the generic error handler.

## [1.1.2] - 2026-10-28

### Changed

- Performance pass on the polling hot path: `/proc/<pid>/cmdline` and
  `/proc/<pid>/stat` use unbuffered chunked reads; cmdlines without an `.exe`
  token are not split when emulator detection is off; Hydra marker results are
  cached per PID + process start tick + marker set so steady-state scans skip
  environ reads; the debug scan summary is only formatted when debug logging is
  enabled and per-executable warning text is built once; and the last working
  IPC socket path is remembered process-wide for new clients. Detection
  behaviour is unchanged.

## [1.1.1] - 2026-10-28

### Changed

- Performance: Hydra marker checks are skipped for blocklisted executables,
  so Wine service processes no longer cost an environ read on every poll; and
  Flatpak/bwrap processes whose raw cmdline contains no emulator token are no
  longer argv-decoded in the emulator scan. Behaviour is unchanged.

## [1.1.0] - 2026-10-15

### Added

- Ed25519-signed update checksums: releases now also publish
  `hydra-rpc.sha256.sig`, a signature over the checksum file. The updater
  verifies it against `UPDATE_PUBLIC_KEYS` embedded in the running script and
  refuses any update whose signature is present but invalid (tampered release
  path). When no signature is published it falls back to checksum + syntax as
  before. Includes `scripts/sign_artifact.py`, `scripts/check_sig.py`,
  `make sign`, RFC 8032 test vectors (`tests/test_ed25519.py`), and a
  multi-key list to make future key rotation safe. The private key lives
  outside the repository (`~/.config/hydra-rpc/signing.key`).
- Offline-hermetic status contract test: `scripts/check_status_contract.py`
  now runs against a throwaway config/cache directory with a stub database, so
  CI needs no network and the check is fast and deterministic.

### Changed

- Updater verification ladder is now: Ed25519 signature (fail closed when
  published) → SHA256 checksum → Python syntax. `--check-update` exercises the
  same path as `--update`.

### Fixed

- `RPCClient.ping()` now treats oversized/malformed IPC frames as a dead
  connection (returns `False`, triggering reconnect) instead of letting the
  `ValueError` escape to the loop's generic error handler.

### Removed

- Dead `wineserver` entry from the default blocklist and example config:
  blocklist candidates must end in `.exe`, so it could never match.

## [1.0.1] - 2026-10-15

### Fixed

- `prune_sessions` no longer raises `TypeError` when a sessions cache mixes
  numeric and string `start_ms` values and exceeds the 256-entry cap
  (sort key now normalises with `int()`).
- `--validate-config` no longer double-prefixes "warning:" for an empty game
  database.

### Added

- README documents the exact `--status --json` field set and the stability
  policy (exact keys enforced by `scripts/check_status_contract.py` in CI).

## [1.0.0] - 2026-10-15

### Added

- Structured `--status --json` report (`version: 1`): timestamp, script path,
  `config_version`, `db` (url, cached_at, cached_age_seconds, entries), `socket`
  (found, path, attempts_tried, last_error), `detected` (with
  `matched_by: database|override|emulator`), `skipped` (with reasons), `notes`.
  Stdout stays pure JSON (diagnostics go to stderr).
- `config_version: 1` in config: legacy configs log a migration hint and missing
  keys use defaults; `ensure_config` writes it for new installs. Schema and
  example updated.
- DB cache diagnostics: fresh-cache age logged at debug level; download failures
  warn explicitly ("using stale cache from X ago with limited detection") and add
  a `notes` entry to the status report.
- Tolerant updater SHA256 check: verifies against `hydra-rpc.sha256` when
  published, refuses on mismatch, otherwise continues with syntax validation.
- Edge-case tests: `test_status_json.py`, `test_config_migration.py`,
  `test_updater_socket.py` (checksum + socket discovery), `test_db_cache.py`
  (fresh/expired/offline cache, `max_activities`). 73 tests total.
- `Makefile` with `install`, `install-user`, `uninstall`, `test`, `lint`, `check` targets.
- `config.example.json` with every supported setting and realistic override examples.
- `hydra-rpc.schema.json` (JSON Schema draft 2020-12) for editor validation of `config.json`.
- `hydra-rpc --status` one-shot diagnostic: prints a terminal table of detected
  processes and why each was or was not matched (matched / unknown / blocklisted /
  hydra-filtered / missing emulator app ID). `--status --json` emits structured
  versioned JSON for scripts and bug reports.
- Richer `--dry-run` output: now shows PID, application ID, and Hydra-marker source
  for each match instead of only exe + display name.
- Stronger config validation:
  - warns on unknown top-level config keys,
  - warns on malformed Discord application IDs (expected all-digit snowflakes),
  - warns when a configured `socket_path` does not exist,
  - `--validate-config` reports missing emulator app IDs and per-override ID problems.
- README: distro-specific install notes (Arch, Fedora, Ubuntu, Nix, Flatpak),
  copy-paste default paths section, "Known issues" section, "How to debug
  a missing game" flowchart, and launcher examples (Hydra, Heroic, Lutris,
  Bottles, Steam).

### Changed

- Source split into `src/` modules (`header`, `config`, `db`, `updater`, `ipc`,
  `detection`, `status`, `proc`, `main`); `./hydra-rpc` is now generated by
  `python3 build.py` and verified AST-identical (`build.py --check` in CI).
  Install and updater flows are unchanged (single-file artifact).
- `SCRIPT_VERSION = "1.0.0"`, included as `script.version` in status reports.

### Release process

- `make sha256` (re)generates the committed `hydra-rpc.sha256` the updater
  verifies against; CI fails if it is stale (`scripts/check_sha.py --check`).
- Tagging `vX.Y.Z` runs the release workflow (bundle check, tests, checksum,
  status contract) and publishes a GitHub Release with `hydra-rpc` +
  `hydra-rpc.sha256` assets.

### Fixed

- README config table: removed duplicated `refresh_unchanged_activities` row.

## [Previous]

- See `git log --oneline` for history before this changelog was introduced.
- Notable existing behavior: multi-activity reporting, session-time preservation,
  emulator support (RetroArch, DuckStation, PCSX2, RPCS3, Dolphin, PPSSPP),
  Hydra-marker mode, blocklists, templates, file logging, arRPC socket recovery,
  `--dry-run`, `--validate-config`, `--check-update` / `--update`.
