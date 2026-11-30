# How to add a function

Every function of MatControl is one plugin: one Python file in `matcontrol/plugins/`. The app finds it automatically. No other file needs to change.

## Steps

1. Copy `matcontrol/plugins/_example.py` to `matcontrol/plugins/<name>.py` (lowercase, no leading underscore; files starting with `_` are ignored).
2. Rename the class. Set `id` (unique, lowercase, used as config key), `name` (German tile label), `icon` (name of a monochrome SVG in `matcontrol/data/icons/`, e.g. `speakers`, `network`, `settings`, `back`; add your own file there when you need one), and `order` (tile position, lower first).
3. Build the detail page in `create_widget(self, ctx)` and return a `QWidget`. Shown when the user clicks beside the tile icon; put all settings and controls here.
3a. Tile (home page, quick-settings style): override `tile_active(ctx)` (`True`/`False` inverts the tile icon (on) or leaves it dim (off), `None` = neutral tile without state) and `tile_subtitle(ctx)` (short German status, e.g. "Update verfügbar", "Aktiv"). Both run on the UI thread every 5 s, so keep them cheap: read cached state or settings, never run slow commands there.
3a2. Attention: override `tile_attention(ctx)` to tint the idle tile icon with the accent color when the plugin wants the user (e.g. an update is pending). It is ignored while `tile_active` is `True`.
3b. On/off: override `toggle(ctx)` to make the tile icon click and the switch in the detail header work. Omit it for plugins without on/off; then the icon click opens the detail page. After changing state outside `toggle`, call `ctx.notify_changed()` so tile and switch refresh immediately.
3c. Own tile content (optional): the home grid has 4 columns; a normal tile is 2 cells wide and 1 high. Set `tile_cells = (2, 2)` for a bigger tile and `tile_pin = "top-right"` to pin it to that corner (the other tiles flow around it). Override `create_tile(ctx)` to return your own widget instead of the icon + title tile. With `has_detail = False` there is no detail page and a tile click calls `tile_clicked(ctx)` instead (use `ctx.request_close()` to slide the popup away after launching another app). `plugins/usage.py` is the example.
4. Keep `PLUGIN = YourPlugin()` at module level. The loader reads exactly this name.
5. Add a test in `tests/` for any logic that does not need a display (command building, parsing).
6. Run `.venv\Scripts\python -m pytest`, then start the app and check the new tile.

## Rules

- UI text is German.
- Look: dark blue-slate, flat, no gradients. All colors derive from one base color in `matcontrol/theme.py`; use `theme.*` constants, never hard-code colors in a plugin.
- Every state change animates. Use `Button`, `Switch` and `Slider` from `matcontrol/widgets.py` instead of `QPushButton`/`QCheckBox`/`QSlider`. For your own animated widget use `Fader` (an animated 0..1 value that repaints the widget); never snap between states.
- Layout stability: a label whose text changes (numbers, status) gets `setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)`, otherwise its text width resizes the whole grid every update. Never scroll horizontally; long text wraps. Vertical scroll areas hide their scrollbar (`ScrollBarAlwaysOff`, wheel only).
- Tests that wait for worker threads or processes use `conftest.wait(ms)`, not `QTest.qWait`.
- Persistent settings: `ctx.settings` (a dict), then `ctx.save()`. Never write config files yourself.
- External commands: use `QProcess` or `subprocess`; other blocking calls (audio, network, HTTP) go through `tasks.run_in_thread(fn, on_done, *args)`. Never block the UI thread. Worker threads must not touch Qt objects. `plugins/audiosplit.py` is a complete real example (cached state for the tile, background refresh, optimistic toggle).
- Commands that need admin rights: run them through an elevated PowerShell (`Start-Process -Verb RunAs`, the UAC prompt), see `matcontrol/network.py` and `plugins/network.py`, the smallest example. Never store passwords.
- A plugin that raises on import is listed as an error on the home page and does not crash the app.
- No secrets in the repo (it is public).
- Do not change core files (`app.py`, `window.py`, `plugin_loader.py`) just to add a function. If the plugin API is missing something, extend `plugin_base.py` and update this file.

## Minimal skeleton

```python
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..plugin_base import Plugin, PluginContext


class HelloPlugin(Plugin):
    id = "hello"
    name = "Hallo"
    icon = "settings"

    def tile_active(self, ctx):
        return None  # or True/False

    def tile_subtitle(self, ctx):
        return "Bereit"

    def create_widget(self, ctx: PluginContext) -> QWidget:
        widget = QWidget()
        QVBoxLayout(widget).addWidget(QLabel("Hallo"))
        return widget


PLUGIN = HelloPlugin()
```
