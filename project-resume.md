# Project Resume

> Instruction for Claude: read this whole file first. Then read every file under "Must read before any change". Do not modify anything until you have fully understood the project. Keep this file updated as you work (see "Maintenance rules").

Last updated: 2026-11-30

## 1. What this project is
MatControl: Python 3 + PySide6 control center for Windows 10/11. A tray popup slides up from the taskbar corner; the home page is a 4-column grid of Samsung-style tiles, one plugin per tile (click icon = on/off, click beside = details). Dark flat theme derived from base color #1a242f, everything animates. UI language German. Public repo `corixien/MatControl`, no secrets.

Plugins: Audio Split (default output plays directly, other outputs get delayed copies via WASAPI loopback, PyAudioWPatch), Netzwerk (state from psutil, restart of the up adapters through UAC), Claude Nutzung (2x1 tile, weekly Claude limit, reset countdown, daily-target line, last value cached as "(alt)" on failed fetches).

Removed when the app moved to Windows: Update (dnf/flatpak). System tile (CPU/RAM/network, psutil, 2x2 pinned top right) is back. Everything Linux (KWin script, pkexec, nmcli, pulse, /proc, install.sh) is gone.

## 2. Must read before any change
1. `AGENTS.md` - commands, layout, conventions, roadmap.
2. `README.md` - user-facing description, install.
3. `HOWTOADDAFUNCTION.md` - how to add a plugin (never edit core files for that).
4. `matcontrol/plugin_base.py`, `matcontrol/plugin_loader.py` - plugin API and discovery.
5. `matcontrol/window.py`, `matcontrol/widgets.py`, `matcontrol/theme.py` - popup, slide animation, placement, animated widgets, colors.
6. `tests/conftest.py` - headless Qt setup, `wait` helper, GC handling.

## 3. How to navigate
- `MatControl.pyw` launcher (no console), `matcontrol/app.py` entry, tray, single instance via a local socket; `__main__.py` CLI (`--minimized`, `--window`).
- `matcontrol/plugins/*.py` one plugin each (`_`-prefixed ignored; `_example.py` = template): `audiosplit.py` (+ `audio_backend.py`), `network.py` (+ `matcontrol/network.py`), `usage.py` (+ `matcontrol/usage.py`).
- `matcontrol/tasks.py` `run_in_thread` for blocking work. `matcontrol/config.py` JSON config (`%APPDATA%\MatControl\config.json`), settings only via `ctx.settings` / `ctx.save()`.
- `matcontrol/icons.py` renders the SVG icons with QtSvg; `matcontrol/data/icons/` holds the plugin icons.
- `install.ps1` creates `.venv`, the Start menu shortcut (`MatControl.pyw`, `matcontrol.ico`) and the Run-key autostart (`pythonw MatControl.pyw --minimized`).

## 4. Commands
Run from the repo folder.
- Install: `powershell -ExecutionPolicy Bypass -File .\install.ps1` (`-NoAutostart`, `-NoDeps`, `-Uninstall`).
- Run: `.venv\Scripts\python -m matcontrol` (or `pythonw MatControl.pyw`).
- Test: `.venv\Scripts\python -m pytest` (headless).
- Restart after code changes: quit from the tray ("Beenden"), start again.

## 5. Invariants and gotchas
- Admin rights only via the UAC prompt (elevated PowerShell), never stored passwords.
- External commands via `subprocess`/`QProcess`; blocking work via `tasks.run_in_thread`; UI thread never blocks; worker threads never touch Qt.
- PortAudio (PyAudioWPatch): device listing and stream opening are serialized by `audio_backend._lock`. Windows sends no loopback audio while the default output is silent: the keep-alive stream on the default output is required.
- Tests waiting on worker threads use `conftest.wait`, not `QTest.qWait`; conftest disables auto GC (GC in a worker thread crashes the event loop).
- Tests never touch real audio devices (autouse fake in `tests/test_audio.py`).
- SVG icons: Qt's SVG image plugin is missing in this PySide6 install; icons are drawn with QtSvg (`icons.py`).
- Labels with changing text use `QSizePolicy.Ignored` horizontally (else tiles resize every update); no horizontal scrolling; scrollbars hidden.
- Writing UTF-8 files from PowerShell 5.1: `Set-Content -Encoding utf8` adds a BOM, and `Get-Content` without `-Encoding utf8` reads them as cp1252 (this double-encoded umlauts once). Edit files with the editor tools instead.
- No scope creep: no linter, no packaging, no new framework unless asked.

## 6. Current state
Windows port in progress and then finished on `main`: Audio Split on WASAPI, Netzwerk with UAC restart, Claude usage tile, install.ps1 with Start menu entry and autostart minimized to the tray. Update plugin and System tile removed. Unverified on hardware: the audible result of Audio Split (copies to real devices were run without errors, not listened to), the UAC restart of adapters, the Claude login window. The user reported small unspecified bugs earlier: ask which ones before guessing.

## Maintenance rules
Update this file when structure, commands, invariants or state change. Bump "Last updated".
