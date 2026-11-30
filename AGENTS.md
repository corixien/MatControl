# AGENTS.md

MatControl: Python 3 + PySide6 control center for Windows 10/11. Tray popup that slides up from the taskbar corner. Home page of Samsung-style tiles, one plugin per tile. UI language German. Public repo (`corixien/MatControl`), no secrets.

## Commands

- Setup: `powershell -ExecutionPolicy Bypass -File .\install.ps1` (creates `.venv`, Start menu entry, autostart; `-NoAutostart`, `-NoDeps`, `-Uninstall`)
- Run from the repo: `.venv\Scripts\python -m matcontrol` (`--minimized` = tray only, `--window` = normal window)
- Test: `.venv\Scripts\python -m pytest` (headless, `QT_QPA_PLATFORM=offscreen` set in `tests/conftest.py`)
- After code changes the running instance must be restarted: quit it from the tray menu ("Beenden"), then start `.venv\Scripts\pythonw.exe MatControl.pyw --minimized`.
- Git: push straight to `main`, never open PRs. If a push is refused by a stale stored credential, use `git -c credential.helper= -c credential.helper='!gh auth git-credential' push origin main`.

## Layout

- `MatControl.pyw` starts the app without a console window (Start menu, autostart). `install.ps1` installs it.
- `matcontrol/app.py` entry, tray, single instance via a local socket (named pipe on Windows). `window.py` popup window, slide animation, placement at the taskbar corner (`_place`), 4-column home grid (`place_tiles`) + detail pages. `widgets.py` animated Card, Tile, Switch, Slider, Button, IconButton, DetailPage, PageStack, Fader, Meter, MetricRow, `icon_for`. `icons.py` renders SVG files with QtSvg (the SVG image plugin is not always installed). `theme.py` colors (base color #1a242f, all other colors derived from its hue) + stylesheet. `plugin_base.py` plugin API. `plugin_loader.py` discovery. `config.py` JSON config in `%APPDATA%\MatControl`. `tasks.py` `run_in_thread`.
- `matcontrol/data/`: `matcontrol.svg` app icon, `matcontrol.ico` for the shortcut, `icons/*.svg` monochrome plugin icons (`speakers`, `network`, `settings`, `back`).
- `matcontrol/plugins/*.py` one plugin each; `_`-prefixed files are ignored (`_example.py` is the template):
  - `audiosplit.py` + `audio_backend.py`: PyAudioWPatch (WASAPI). The default output is captured as a loopback and plays directly; each selected other output gets a copy, delayed by its own amount (queue per output, the delayed one waits until its buffer holds the delay), with a software volume. A silent keep-alive stream on the default output keeps Windows delivering the loopback. Every PortAudio call that opens or lists devices goes through `_lock`.
  - `network.py` + helper `matcontrol/network.py`: state from psutil (an up adapter with an IPv4 address); restart of the up adapters through an elevated PowerShell (`Start-Process -Verb RunAs`, UAC). Exit code 1223 = UAC dismissed.
  - `usage.py` + `matcontrol/usage.py`: 2x1 tile, weekly Claude limit, reset countdown and a bar line at the daily target (14.3 % x started days since the reset). Last value cached in `ctx.settings` ("(alt)" when a fetch fails). Fetches `api.anthropic.com/api/oauth/usage` with the Claude Code OAuth token from `%USERPROFILE%\.claude\.credentials.json` (read only, never refreshed/stored/logged), in a worker thread at most every 5 min. Click opens Claude Desktop (`claude-desktop` / `claude-desktop-msstore`), or runs `claude auth login` in a `cmd` window when logged out/expired (`UsageError.login`).
- system.py + sysstats.py: 2x2 tile pinned top right, CPU/RAM from psutil, network rate from psutil.net_io_counters without virtual adapters; click opens 	askmgr.
- Adding a function: follow `HOWTOADDAFUNCTION.md`. Do not edit core files for that.

## Conventions

- Admin rights only through the Windows UAC prompt (see `matcontrol/network.py`), never stored passwords.
- External commands via `subprocess` or `QProcess`; blocking work (audio, network, HTTP) via `tasks.run_in_thread`. UI thread never blocks.
- PyAudioWPatch/PortAudio: never open or list devices from two threads at once (`audio_backend._lock`).
- Tests that wait on worker threads use `tests/conftest.py:wait`, not `QTest.qWait` (it starves threads). Worker threads must not call Qt. `conftest` also disables automatic GC and collects between tests: GC inside a worker thread destroys Qt objects from the wrong thread and crashes the event loop.
- Tests never touch real audio devices: `tests/test_audio.py` replaces the PyAudio instance with a fake (autouse fixture).
- Everything animates (Fader); colors only from `theme.py`; flat tones, no gradients.
- Layout stability: labels whose text changes (values, status lines) use `QSizePolicy.Ignored` horizontally, otherwise the text width resizes the tiles every update. No horizontal scrolling anywhere; scrollbars are hidden (wheel scrolling only, and only when the content does not fit).
- Settings only through `ctx.settings` / `ctx.save()`.
- Icons are bundled SVGs in `matcontrol/data/icons`; there is no icon theme on Windows.
- No scope creep: no linter, no packaging, no new framework unless asked.

## Roadmap

Done: skeleton, tray, plugin loader; Audio Split (WASAPI, per-output delay); Network; Claude usage tile; Windows install (venv, Start menu entry, autostart minimized to the tray).
Removed on the move to Windows: Update (dnf/flatpak). System tile restored with psutil (system.py + sysstats.py, click opens taskmgr).
Open: nothing planned. Known: the user reported unspecified small bugs, ask which ones.
