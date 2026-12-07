# hydra-rpc

[![Tests](https://github.com/skypetroller/hydra-rpc/actions/workflows/test.yml/badge.svg)](https://github.com/skypetroller/hydra-rpc/actions/workflows/test.yml)

Show `Playing <Game>` in Discord for Windows games running on Linux through Hydra,
Proton, Wine, or another compatible launcher.

See [CHANGELOG.md](CHANGELOG.md) for release notes and
[config.example.json](config.example.json) for a fully commented-by-example config.
`hydra-rpc.schema.json` provides JSON Schema validation for `config.json`.

## Features

- Detects Windows games running through Proton, Proton GE, UMU-Proton, and Wine.
- Detects native emulators RetroArch, DuckStation, PCSX2, RPCS3, shadPS4, Dolphin,
  and PPSSPP when enabled,
  showing the emulator as the activity with the ROM title in the details.
- Works with Hydra, Heroic, Lutris, Bottles, Steam, and similar launchers.
- Can publish multiple detected game activities at once.
- Saves session start times and process identity so a watcher restart can preserve elapsed
  time without confusing a reused PID with the old game.
- Supports custom activity names and optional Discord fields such as `details`, `state`,
  `assets`, and `buttons`.
- Supports blocklists by executable, Discord application ID, or game/emulator name.
- Includes `--dry-run`, `--status` / `--status --json`, and `--validate-config`
  troubleshooting commands (detection table with match reasons, no Discord traffic).
- Includes explicit `--check-update` and `--update` commands.
- Supports optional file logging and automatic arRPC socket recovery.
- Enforces a single watcher instance; `--status`, `--validate-config`, and
  `--dry-run` still work alongside it.
- Includes an optional Hydra-marker mode that can reduce conflicts with other launchers' RPC.

The tool intentionally reports games generically. It does not add launcher names to your
Discord activity. Hydra-marker mode is a best-effort process filter, not a direct
integration with Hydra or other launchers.

## How It Works

```text
Game.exe running through Wine/Proton
              |
       hydra-rpc scans /proc
              |
  Matches the executable to Discord's game database
              |
   Sends Rich Presence to arRPC over its IPC socket
              |
       Vesktop or another arRPC client displays it
```

By default, the script checks for running `.exe` arguments every 5 seconds. The Discord
game database is cached locally for 7 days; a long-running watcher refreshes it again
after the TTL, with at least one hour between refresh attempts. If no usable database
exists (for example, the first run is offline), the watcher retries after about a minute
and backs off up to an hour instead of waiting for the full TTL. Activities are refreshed
periodically so a lost arRPC connection can be detected and restored.

Only processes owned by the same user are scanned. A `.exe` argument is reported only
when the process shows Wine/Proton/UMU evidence (a loader in argv, the `.exe` as
`argv[0]`, or a Wine/Proton environment variable), so a native editor or file manager
opening a Windows executable is not mistaken for a running game.

When emulator support is enabled, native emulator processes are detected the same way:
the ROM or game path is read from the emulator's command line and the ROM filename is
shown in the activity details. Emulator matching uses exact executable names (such as
`dolphin-emu`) or exact Flatpak app IDs, not generic substrings.

## Requirements

- Linux
- Python 3.11 or newer (no extra Python packages are required)
- A running [arRPC](https://github.com/OpenAsar/arrpc) server, either standalone or
  provided by your Discord client
- A Discord client that consumes arRPC, such as [Vesktop](https://github.com/Vencord/Vesktop)
  with its **WebRichPresence (arRPC)** support enabled, ArmCord, or browser Discord with
  the arRPC extension/userscript

The official native Discord desktop client is not supported because it does not consume
arRPC. It has its own process detection, which commonly misses Wine/Proton games.

## Quick Start

### 1. Install

Copy-paste defaults (paths used below):

```text
script:  /usr/local/bin/hydra-rpc   (system) or ~/.local/bin/hydra-rpc (user)
config:  ~/.config/hydra-rpc/config.json
cache:   ~/.cache/hydra-rpc/detectable.json
service: ~/.config/systemd/user/hydra-rpc.service
```

The easiest installation uses `/usr/local/bin`, which matches the included startup files:

```sh
git clone https://github.com/skypetroller/hydra-rpc.git
cd hydra-rpc
sudo make install
# or without make:
# sudo install -Dm755 hydra-rpc /usr/local/bin/hydra-rpc
```

If you do not want to use `sudo`, install it in your home directory instead:

```sh
make install-user
# or without make:
# mkdir -p ~/.local/bin
# install -Dm755 hydra-rpc ~/.local/bin/hydra-rpc
```

The included `.desktop` and systemd files assume `/usr/local/bin/hydra-rpc`. If you use
`~/.local/bin`, change their `Exec=` or `ExecStart=` line to
`/home/your-user/.local/bin/hydra-rpc`.

#### Distro notes

- **Ubuntu / Debian / Mint / Pop!_OS**: `sudo apt install python3 git`; no extra
  Python packages needed. Use `sudo make install`, then the systemd user service.
- **Fedora / Nobara / Bazzite**: `sudo dnf install python3 git`; SELinux does not
  block `/proc` scanning. Same `sudo make install` path works.
- **Arch / CachyOS / EndeavourOS / Manjaro**: `sudo pacman -S python git`; use
  `sudo make install`. Keep `~/.local/bin` on `PATH` if you use `make install-user`.
- **NixOS / Home Manager**: the script is dependency-free Python, so wrap it as a
  package or run it from `~/.local/bin` via `make install-user`; point
  `ExecStart=` at your Nix store path or `~/.local/bin/hydra-rpc`.
- **Flatpak Discord / Vesktop**: the watcher itself runs on the host (not in the
  Flatpak). The Discord *client* sandbox must be able to see the arRPC socket —
  see "Known issues: Flatpak" below. Prefer a native/host Discord client when
  possible.

### 2. Check the connection

If you use Vesktop, open **Vesktop Settings** and enable **Rich Presence via arRPC**.
If you use a separate arRPC server, also enable Vencord's **WebRichPresence (arRPC)**
plugin and start arRPC first. Other Discord clients may have a similarly named setting.

With arRPC and your Discord client running, check the connection:

```sh
hydra-rpc --validate-config
```

You should see that the game database loaded and an arRPC socket was found.

### 3. Start the watcher

```sh
hydra-rpc
```

Leave it running, launch a supported game, and check your Discord profile. Stop a
foreground watcher with `Ctrl-C`.

### 4. Start it automatically

Use the included systemd user service:

```sh
mkdir -p ~/.config/systemd/user
cp hydra-rpc.service ~/.config/systemd/user/
systemctl --user enable --now hydra-rpc.service
```

Or use the included desktop autostart entry:

```sh
mkdir -p ~/.config/autostart
cp hydra-rpc.desktop ~/.config/autostart/
```

Use only one startup method. A single-instance lock makes a duplicate watcher
exit cleanly, but one startup method keeps logs and restarts predictable.

## Choose A Mode

### Generic mode

Generic mode reports supported games regardless of which launcher started them. It is the
default when `hydra_only` is `false` or missing.

To enable it explicitly:

1. Open `~/.config/hydra-rpc/config.json` in a text editor. You can use
   `xdg-open ~/.config/hydra-rpc/config.json`.
2. Add or change this setting inside the existing JSON object:

   ```json
   "hydra_only": false
   ```

3. Restart the watcher:

   ```sh
   systemctl --user restart hydra-rpc.service
   ```

   If you use autostart or run it manually, stop and start the watcher again instead.

The `hydra_markers` setting has no effect in generic mode.

### Hydra-marker mode

This mode does not inspect which launcher truly started a game, and it does not disable or
monitor another launcher's RPC. It reports a game only when its visible process command
line or environment contains a Hydra marker. Enable it when another launcher has its own
Rich Presence and you want to reduce duplicate reporting:

```json
"hydra_only": true
```

The default markers are `hydralauncher` and `/opt/hydra/`. If Hydra is installed elsewhere,
add a distinctive path to `hydra_markers`:

```json
{
  "hydra_only": true,
  "hydra_markers": ["/path/to/hydra"]
}
```

Do not use a generic `gameid=umu-` marker unless it is unique to your installation, since
other launchers can also use UMU.

## Emulated games

ROM support is off by default. To turn it on:

1. Open `~/.config/hydra-rpc/config.json` in a text editor.
2. Add this setting inside the existing JSON object:

   ```json
   "emulators_enabled": true
   ```

3. Save the file and restart the watcher.

What happens next:

1. Load a game in RetroArch, DuckStation, PCSX2, RPCS3, shadPS4, Dolphin, or
   PPSSPP.
2. The watcher reads the ROM or game path from the emulator's command line. An
   emulator sitting idle in its menu, with no game loaded, is not reported.
   Detection uses the emulator's exact executable name (for example
   `dolphin-emu`), an AppImage filename, or a Flatpak app ID, so unrelated apps
   named `dolphin` are ignored. Only Flatpak/bwrap wrappers are scanned for an
   emulator later in their arguments. Wrapper scripts are recognized when they
   are `argv[1]` of a shell, `env`, `perl`, or Python interpreter; a wrapper
   invoked directly is ignored. ROM paths passed as `--exec=`/`-exec=` or
   `--rom=`/`-rom=` are recognized. shadPS4 games are read from its
   `--game`/`-g` argument, a positional PKG or eboot path, or a PS4 title ID
   such as `CUSA00900`.
3. Discord shows the emulator as the activity, with the ROM title underneath — for
   example, `Playing RetroArch` with `Super Mario World` below it.

RetroArch, PCSX2, and Dolphin already have Discord application IDs, so they work as
soon as you enable this. DuckStation, RPCS3, shadPS4, and PPSSPP do not, so they are
skipped until you add an ID. Create one free at
<https://discord.com/developers/applications>, then add it like this:

```json
{
  "emulators_enabled": true,
  "emulator_application_ids": {
    "duckstation": "YOUR_DUCKSTATION_APP_ID",
    "rpcs3": "YOUR_RPCS3_APP_ID",
    "shadps4": "YOUR_SHADPS4_APP_ID",
    "ppsspp": "YOUR_PPSSPP_APP_ID"
  }
}
```

To check what the watcher sees without sending anything to Discord, run:

```sh
hydra-rpc --dry-run
```

For control over one specific ROM, add an override. The key is the emulator name, a
colon, and the lowercase ROM title:

```json
{
  "emulator_overrides": {
    "retroarch:super mario world": {
      "id": "123456789012345678",
      "name": "Super Mario World"
    }
  }
}
```

Emulator games obey `hydra_only` like everything else: with it enabled, only emulators
launched with visible Hydra markers are reported. They also obey `max_activities`,
`blocklist_ids`, `blocklist_names`, templates, and `rich_activity`.

## Updating

Check for an update without changing anything:

```sh
hydra-rpc --check-update
```

Install the latest signed release:

```sh
hydra-rpc --update
```

If it is installed in `/usr/local/bin`, use:

```sh
sudo /usr/local/bin/hydra-rpc --update
```

The updater uses HTTPS, preserves executable permissions, and replaces the file
atomically. Restart the watcher after updating. It is explicit and does not
update silently at startup.

Before installing, the download is verified in layers:

1. **Ed25519 signature** — `hydra-rpc.sha256.sig` (a signature over the exact
   bytes of the checksum file) must verify against a release key embedded in
   the running script (`UPDATE_PUBLIC_KEYS`). Signed releases are mandatory: a
   missing, malformed, or non-verifying signature is a hard failure.
2. **SHA256 checksum** — the downloaded script must match `hydra-rpc.sha256`.
3. **Version check** — the signed `version X.Y.Z` line in the checksum file must
   match `SCRIPT_VERSION` in the downloaded script, and the update must not be
   older than the running version. Downgrades are refused.
4. **Syntax check** — always performed after the signature and checksum pass.

Transient checksum or signature mismatches are retried once, covering the brief
window where a freshly published release and its metadata can disagree on the
release CDN. `--check-update` reports HTTP or network errors for metadata
separately instead of treating them as "not signed". The updater downloads the
`releases/latest/download/...` assets, so it never sees a script, checksum, and
signature from different commits.

Installs running 1.2.4 or earlier still check the legacy `main` branch. The
signed bundle, checksum, and signature remain committed and CI-verified on
`main` so those installs can update to a release-asset build; 1.2.5 and newer
then use `releases/latest/download/...`.

Downloaded update metadata, the script, and the game database are size-capped,
so a malformed or hostile response cannot exhaust memory. Releases attach
`hydra-rpc`, `hydra-rpc.sha256`, and `hydra-rpc.sha256.sig`.
Key rotation ships a release whose `UPDATE_PUBLIC_KEYS` lists both the old and
the new key, so existing installs keep updating; the signing key is then
switched. Verify a checkout with `make verify` or `python3 scripts/check_sig.py`.

## Troubleshooting

Preview detection without sending anything to Discord (`--dry-run` now shows
PID, application ID, Hydra sources, and skip reasons):

```sh
hydra-rpc --dry-run
```

One-shot status table — which processes were seen and why each was or was not
matched (no Discord traffic). Ideal for bug reports:

```sh
hydra-rpc --status
hydra-rpc --status --json > status.json
```

`--status --json` emits a stable, versioned object (stdout is pure JSON;
diagnostics go to stderr). Top-level shape (`version: 1`):

```json
{
  "version": 1,
  "timestamp": "2026-10-15T12:00:00Z",
  "script": {"path": "/usr/local/bin/hydra-rpc", "version": "1.2.6"},
  "config_version": 1,
  "db": {"url": "...", "cached_at": 1729000000, "cached_age_seconds": 3600, "entries": 10154},
  "socket": {"found": true, "path": "/run/user/1000/discord-ipc-0", "attempts_tried": ["..."], "last_error": ""},
  "detected": [{"exe": "Game.exe", "app_id": "123", "game_name": "Game", "display_name": "Game", "pid": 1234, "kind": "wine", "matched_by": "database|override|emulator", "sources": []}],
  "skipped": [{"exe": "foo.exe", "pid": 1235, "kind": "wine", "reason": "unknown: ...", "app_id": "", "sources": []}],
  "notes": ["database download failed; using stale cache from 8d ago"]
}
```

Field names are contractual: `scripts/check_status_contract.py` (run in CI and via
`make status-contract`) asserts the exact top-level and per-entry key sets, so
renames or removals fail loudly. Additive fields are allowed but should be
announced in the changelog. `version: 1` marks the shape; bump it only with a
breaking change.

Validate config (including `rich_activity`), database, socket, and application-ID
formats:

```sh
hydra-rpc --validate-config
```

### How to debug a missing game

```text
1. Is the game running?
     no  -> launch it, then re-run hydra-rpc --status
     yes -> 2. Is its .exe visible in /proc?
2. grep -a -o -E '[^ ]+\.exe' /proc/*/cmdline | sort -u
     no  -> wrapper/sandbox hides the command line (Proton/UMU quirk,
            isolated PID namespace); try the launcher's native mode or an override
            with the visible exe name
     yes -> 3. Is it in Discord's detectable database?
3. hydra-rpc --status  (look for "unknown: not in database")
     no  -> if the reason says "ambiguous executable basename", add an
            "overrides" entry for the exe + Discord application ID; otherwise
            add an override for the missing game
     yes -> 4. Is arRPC connected?
4. hydra-rpc --validate-config; ls -l "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"/discord-ipc-*
     no socket -> start arRPC / enable WebRichPresence (arRPC) in Vesktop,
                  check Flatpak overrides and multiple-server conflicts below
     socket ok but still missing -> check blocklists, hydra_only filtering,
                  and emulator app IDs in --status reasons
```

### Launcher examples

- **Hydra**: launch the game from Hydra, run `hydra-rpc --status`, confirm the
  `.exe` row says `matched` (or `hydra-filtered` if `hydra_only` is on without a
  marker). Default `hydra_only: false` reports Hydra games like any other launcher.
- **Heroic (Wine/Proton)**: launch via Heroic, check `--status` for
  `Game.exe matched`. UMU-based runs may show long `umu` wrapper lines — the
  underlying `.exe` is still detected.
- **Lutris / Bottles**: same flow; if two launchers wrap the same exe, generic mode
  reports it once. Use `hydra_only: true` only to suppress non-Hydra duplicates.
- **Steam (Proton)**: Steam games appear as `Game.exe` under `steamapps/common`;
  `--status` confirms the mapping. No Steam-specific config needed.
- **RetroArch (emulator)**: enable `emulators_enabled: true`, load a ROM, check
  `--status` for `emulator:retroarch:<rom> matched`. Idle emulator menus (no ROM)
  are intentionally not reported.

Check the watcher service and its logs:

```sh
systemctl --user status hydra-rpc.service
journalctl --user -u hydra-rpc.service -f
```

Check that arRPC created an IPC socket:

```sh
ls -l "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"/discord-ipc-*
```

If multiple arRPC servers are running, set an exact socket path in
`~/.config/hydra-rpc/config.json`:

```json
{
  "socket_path": "${XDG_RUNTIME_DIR}/discord-ipc-0"
}
```

If a game is not recognized, add an override as described in the configuration section.
To download a fresh game database, remove the cache and restart:

```sh
rm -f ~/.cache/hydra-rpc/detectable.json
```

For a Flatpak Discord client, sandbox permissions may hide the socket. You may need an
override similar to:

```sh
flatpak override --user --filesystem=xdg-run/discord-ipc-0 <app-id>
```

Optional file logging can be enabled with the `log_file` setting. For example:

```json
{
  "log_file": "~/.cache/hydra-rpc/hydra-rpc.log",
  "log_level": "info"
}
```

## Configuration

The configuration file is `~/.config/hydra-rpc/config.json`. It is created automatically
the first time the watcher runs, containing only `config_version`. Defaults stay in
the script, so existing files are not overwritten and newly added defaults (including
blocklist entries) continue to apply. Add settings manually when needed.

| Setting                    | Default                         | Description                                      |
| -------------------------- | ------------------------------- | ------------------------------------------------ |
| `config_version`           | `1`                             | Config format version (migration hint if older)   |
| `poll_seconds`             | `5`                             | How often to scan running processes (minimum 1)  |
| `activity_refresh_seconds` | `60`                            | How often to refresh active activities            |
| `refresh_unchanged_activities` | `true`                      | Resend identical activities as a liveness probe; when `false`, unchanged payloads are skipped and the connection is verified with a tiny IPC ping instead |
| `max_activities`           | `0` (all)                       | Use `1`-`10` to limit reported games              |
| `db_url`                   | Discord endpoint                | Source of the executable database                 |
| `db_ttl_seconds`           | `604800` (7 days)               | How long the database cache stays fresh           |
| `socket_dir`               | `$XDG_RUNTIME_DIR`              | Directory used for automatic socket discovery     |
| `socket_path`              | Automatic                       | Exact arRPC socket path (warns if missing)        |
| `max_socket_attempts`      | `3`                             | Maximum automatic socket paths tried (1-10)       |
| `hydra_only`               | `false`                         | Enable best-effort Hydra-marker filtering        |
| `hydra_markers`            | Hydra path markers              | Markers used by Hydra-marker mode                |
| `emulators_enabled`        | `false`                         | Detect 7 supported emulators                    |
| `emulator_application_ids` | RetroArch/PCSX2/Dolphin preset | Per-emulator Discord application IDs (all-digit; empty = unconfigured) |
| `emulator_activity_template` | `"{emulator_name}"`           | Template for the emulator activity name          |
| `emulator_overrides`       | `{}`                            | Per-emulator or per-ROM application mappings     |
| `blocklist`                | Wine service processes          | Executable names never reported (defaults are always applied; entries add to them) |
| `blocklist_ids`            | `[]`                            | Discord application IDs never reported (all-digit) |
| `blocklist_names`          | `[]`                            | Case-insensitive game, emulator, or ROM names never reported |
| `activity_template`        | `"{game_name}"`                | Template for the activity name                   |
| `rich_activity`             | `{}`                            | Additional Discord activity fields               |
| `log_file`                 | `""`                            | Optional log file                                |
| `log_level`                | `"info"`                        | `debug`, `info`, `warning`, or `error`            |
| `overrides`                | `{}`                            | Manual executable-to-application mappings (all-digit IDs) |

Copy [config.example.json](config.example.json) to
`~/.config/hydra-rpc/config.json` as a starting point. Unknown top-level keys
and non-digit application IDs produce startup warnings; run
`hydra-rpc --validate-config` to check. Editors can use
[hydra-rpc.schema.json](hydra-rpc.schema.json) for autocompletion and validation.

If the config file exists but is unreadable, malformed JSON, or not a JSON object,
hydra-rpc exits with status 1 and prints the parse error instead of silently
using defaults. This prevents a typo from disabling blocklists or other safety
settings. Delete the file (or fix it) to continue; a missing file still starts
from defaults.

`config_version` tracks the config format: configs written before it existed log
a one-time migration hint and missing keys simply use defaults.

### Activity customization

`activity_template` supports `{game_name}`, `{exe}`, and `{app_id}`. The same placeholders
work inside `rich_activity`:

```json
{
  "activity_template": "{game_name} [custom]",
  "rich_activity": {
    "details": "Playing {game_name}",
    "state": "Executable: {exe}",
    "assets": { "large_image": "cover" }
  }
}
```

The application ID remains the game's Discord application, so a client may use the
registered application name when displaying the activity.

`rich_activity` values are validated: text fields are limited to 128 characters,
`assets` accepts only `large_image`, `large_text`, `small_image`, and `small_text`,
`party.size` is a `[current, max]` pair of non-negative integers, `buttons` holds at
most two `{label, url}` entries with `http(s)` URLs, and `instance` is a boolean.
`--validate-config` reports invalid or reserved fields; the watcher logs the problem
and ignores the invalid block rather than sending it to Discord.

### Ignoring games

Use application IDs or case-insensitive names when an executable blocklist is not
specific enough:

```json
{
  "blocklist_ids": ["123456789012345678"],
  "blocklist_names": ["Demo Game", "RetroArch"]
}
```

`blocklist_names` matches Wine game names and, for emulators, the ROM title,
emulator profile (`retroarch`), or display name (`RetroArch`). A missing
`blocklist` uses the built-in service list; custom entries are added to that
list rather than replacing it, so new built-in entries still reach existing
configs.

For a game missing from Discord's database, add a manual mapping:

```json
{
  "overrides": {
    "somegame.exe": {
      "id": "123456789012345678",
      "name": "Some Game"
    }
  }
}
```

## Limitations

- Linux only; the watcher uses `/proc`.
- Windows games running through Wine/Proton are supported; native Linux binaries are not
  scanned, except for the seven supported emulators when `emulators_enabled` is true.
- A game must be in Discord's detectable database or have an override. Emulated games
  additionally need a configured Discord application ID for their emulator.
- The game process must expose its `.exe` in a visible command line; unusual wrappers,
  sandboxes, or isolated PID namespaces may not work. Emulators must expose the ROM or
  game path in their command line; an emulator idling in its menu is not reported.
- Discord or the client may choose how many simultaneous activities to display.
- The tool does not add launcher-specific labels or provide true launcher-origin detection.
- Hydra-marker mode can miss games or match another launcher if its process information
  contains the same configured marker.

### Known issues

- **Flatpak Discord / Vesktop**: the sandbox hides `xdg-run/discord-ipc-*` by
  default, so the host watcher finds no socket. Allowlist it, e.g.
  `flatpak override --user --filesystem=xdg-run/discord-ipc-0 <app-id>`, then
  re-run `hydra-rpc --validate-config`. Prefer host-native clients when possible.
- **Multiple arRPC instances**: two servers (e.g. Vesktop + standalone arRPC, or
  two Discord clients) create `discord-ipc-0`, `discord-ipc-1`, ... The watcher
  tries the first `max_socket_attempts` in order; activity may appear in only one
  client. Pin `socket_path` to the client you actually use.
- **Proton / UMU path quirks**: UMU/Proton wrappers expose long `umu-run` or
  `pressure-vessel` command lines; detection still works as long as the trailing
  `Game.exe` is visible. If your launcher isolates the PID namespace or rewrites
  argv, `--status` shows no row — use native launcher mode or check for a wrapper
  update.
- **Hydra-marker false positives/negatives**: markers are substring matches on
  cmdline + environment. A generic marker like `gameid=umu-` matches other
  launchers; a too-specific marker misses Hydra moved to another path. Keep the
  defaults plus one install-unique path, and verify with `--status` (`sources`
  column shows `hydra` when a marker hit).

## Development

Sources live in `src/` (`header`, `config`, `db`, `updater`, `ipc`,
`detection`, `status`, `proc`, `main`); `./hydra-rpc` is the generated
single-file bundle — edit `src/`, then run `python3 build.py` (CI enforces
they match via `build.py --check`). Install and self-update flows still use
the single file.

Run the dependency-free test suite:

```sh
python3 -m unittest discover --start-directory tests --verbose
# or:
make test
make lint   # syntax + JSON schema/example validation
make check  # verify + test + lint + status-contract
```

CI runs the suite on Python 3.11 through 3.14 (3.11 is the minimum supported
version, also declared in `pyproject.toml`) and runs `ruff check .` with the
pinned version in `.github/workflows/test.yml`. Install it locally with
`python3 -m pip install ruff==0.17.6`.

`make sha256` regenerates the committed `hydra-rpc.sha256` the updater
verifies (including its `version X.Y.Z` line); `make sign` signs it into
`hydra-rpc.sha256.sig` using the private key at
`~/.config/hydra-rpc/signing.key` or `$HYDRA_RPC_SIGNING_KEY`
(hex/base64, never committed). The key file must be owner-only
(`chmod 600`); the signer refuses group/world-readable keys and imports only
`scripts/ed25519_sign.py` (which in turn imports the curve code from
`src/ed25519.py`), never executing the release bundle. Signing helpers are not
included in the shipped script. Commit the bundle, checksum, and signature
together; CI fails when the signature is stale (`scripts/check_sig.py`). The
public half is embedded in the script (`UPDATE_PUBLIC_KEYS`, fingerprint
`1215387a4796f96d`). Tagging `vX.Y.Z` publishes a stable GitHub Release with
the three files as assets (see `.github/workflows/release.yml`). Keep those
three files committed on `main` until the legacy updater path used by 1.2.4
and earlier is retired. Use a prerelease tag such as `vX.Y.Z-rc1` for risky
builds: the workflow marks tags with a `-` suffix as GitHub pre-releases,
which `releases/latest` ignores, so normal updaters stay on the stable
release.

Tests and lint run automatically for pushes and pull requests through GitHub
Actions; workflow actions are pinned by commit SHA.

## License

[MIT](LICENSE)
