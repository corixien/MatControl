# MatControl

Small control center for Windows 10/11. A popup from the tray, a home page of tiles, one per function. Click a tile icon to switch it on/off, click beside it for the details and settings (like Samsung quick settings). Dark theme from one base color (`#1a242f`), everything animates.

Plugins:

- Audio Split: play the sound of the default output on other outputs too, each with its own delay. Choose the outputs, volume and delay per output (ms), so devices with different latency, e.g. wired and Bluetooth, play in sync. The default output keeps playing directly; no virtual cable needed.
- System: view-only 2x2 tile with CPU, RAM and network speed (psutil). A click opens the Task Manager.
- Netzwerk: shows the connection state; click the icon to restart all active network adapters. Windows asks for administrator rights (UAC).
- Claude Nutzung: 2x1 tile with the weekly Claude limit used so far (claude.ai and Claude Code together), the time until reset, and a thin line in the bar at the daily target (14.3 % per started day of the week, counted from the weekly reset). The last value is remembered and shown with "(alt)" when a fetch fails. If Claude Code is logged out, run `claude auth login`; a click on the tile starts the sign-in in a console window. A click on a logged-in tile opens Claude Desktop.

The UI is German.

## Install

Open PowerShell in the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1              # venv, Start menu entry, autostart
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoAutostart # without autostart
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall   # remove the entries (config stays)
```

The script needs Python 3.12 or newer on the PATH and no administrator rights. At every login MatControl starts minimized to the tray. A second start only opens the popup of the running instance. Re-run `install.ps1` if you move the repository.

## Run from the repository (development)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m matcontrol
```

`--minimized` starts in the tray only, `--window` opens a normal window instead of the popup. Config lives in `%APPDATA%\MatControl\config.json`.

## Test

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## Add a function

See [HOWTOADDAFUNCTION.md](HOWTOADDAFUNCTION.md).
