# LTH Overlays

Free iRacing overlays for the LTH community: standings, relative, inputs, track map, weather, fuel and more, plus a
stream package (browser sources, scenes and a Studio) for OBS. Windows 10 / 11, no admin rights, no drivers. It only
reads the telemetry that iRacing shares with every program.

## Install

1. Download `LTH-Overlays-<version>-win64.zip` from [Releases](https://github.com/Djironix/lth-overlay/releases/latest).
2. Extract the whole zip to a folder, for example `Documents\LTH Overlays`.
3. Run `LTH Overlays.exe`. The app lives next to the clock. Updates come in the app (Control Center > General).

Settings, logs and laps are in `%APPDATA%\LTH Overlays`. To uninstall, turn off "Start with Windows" in General, then
delete both folders. The build is not code-signed, so SmartScreen may show "More info > Run anyway" the first time.

If something goes wrong, the app steps aside instead of hurting your PC: it limits its own memory, closes itself if it
stops responding, and starts in safe mode after several crashes in a row (`lth_overlays/guard.py`).

## Run from source

Python 3.13:

```
pip install --require-hashes --no-deps --only-binary=:all: -r packaging/requirements-test.txt
python run.py --demo
```

`--demo` is a synthetic race, so it works without iRacing and also on Linux.

## Test

```
ruff check --select F,E9 .
python -m pytest -q
```

On a machine without a screen set `QT_QPA_PLATFORM=offscreen`. Every push runs the tests on Linux and Windows, then
builds the package and tries it on real Windows (`.github/workflows/ci.yml`, `tools/smoke_windows.py`).

## Build

```
python packaging/build_dist.py
```

Works on Windows and Linux, writes to `dist/`. The Python archive and all libraries are pinned with SHA-256
(`packaging/requirements-*.txt`, updated with `tools/update_lock.py`). Releases: Actions > Release > Run workflow.

## Code

- `lth_timing/`: telemetry, timing engine, sessions, laps (no UI)
- `lth_overlays/`: overlays, Control Center, stream package, updater
- `lth_boot.py`: applies a downloaded update at start, goes back to the old version if the new one does not start
- `docs/`: design notes (in Lithuanian)

Third-party software and files: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Not affiliated with iRacing.com
Motorsport Simulations.
