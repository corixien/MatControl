"""Network: shows the connection state; restarts all active adapters (admin rights via the UAC dialog).

Tile: the icon inverts while the restart runs; the status line shows the connection state.
Clicking the icon (or the switch on the detail page) restarts. Windows asks for admin rights (UAC).
"""

import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .. import network, theme
from ..plugin_base import Plugin, PluginContext
from ..tasks import run_in_thread
from ..widgets import Button

STATE_STALE_S = 10.0
RECHECK_DELAY_MS = 3000  # the adapters need a moment to come back


class NetworkPlugin(Plugin):
    id = "network"
    name = "Netzwerk"
    icon = "network"
    order = 30

    def __init__(self) -> None:
        self.state: str | None = None  # "connected" / "disconnected"
        self.state_error: str | None = None
        self.last_result: str | None = None  # "Abgebrochen" / "Fehlgeschlagen (Code N)" until the next restart
        self._ctx: PluginContext | None = None
        self._state_at = 0.0
        self._fetching = False
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    # connection state

    def refresh_state(self, ctx: PluginContext) -> None:
        if self._fetching or self._running:
            return
        self._fetching = True
        run_in_thread(network.current_state, lambda result, error: self._state_ready(ctx, result, error))

    def _state_ready(self, ctx: PluginContext, result: str | None, error: Exception | None) -> None:
        self._fetching = False
        self._state_at = time.monotonic()
        before = (self.state, self.state_error)
        if error is not None:
            self.state, self.state_error = None, str(error)
        else:
            self.state, self.state_error = result, None
        if (self.state, self.state_error) != before:
            ctx.notify_changed()

    # tile

    def tile_active(self, ctx: PluginContext) -> bool | None:
        if not self._running and time.monotonic() - self._state_at > STATE_STALE_S:
            self.refresh_state(ctx)
        return self._running

    def tile_subtitle(self, ctx: PluginContext) -> str:
        if self._running:
            return "Wird neu gestartet …"
        if self.last_result:
            return self.last_result
        if self.state_error:
            return "Netzwerk nicht erreichbar"
        if self.state is None:
            return "Prüfe …"
        return network.describe_state(self.state)

    def toggle(self, ctx: PluginContext) -> None:
        self.restart(ctx)

    # restart

    def restart(self, ctx: PluginContext) -> None:
        if self._running:
            return
        self._ctx = ctx
        self._running = True
        self.last_result = None
        ctx.notify_changed()
        run_in_thread(network.restart_adapters, lambda code, error: self._finished(ctx, code, error))

    def _finished(self, ctx: PluginContext, code: int | None, error: Exception | None) -> None:
        self._running = False
        if error is not None:
            self.last_result = "Fehlgeschlagen"
        elif code == 0:
            self.last_result = None
        elif code == network.CANCELLED:
            self.last_result = "Abgebrochen"
        else:
            self.last_result = f"Fehlgeschlagen (Code {code})"
        self._state_at = 0.0
        ctx.notify_changed()
        self.refresh_state(ctx)
        QTimer.singleShot(RECHECK_DELAY_MS, lambda: self.refresh_state(ctx))

    # detail page

    def create_widget(self, ctx: PluginContext) -> QWidget:
        return NetworkPage(self, ctx)


class NetworkPage(QWidget):
    def __init__(self, plugin: NetworkPlugin, ctx: PluginContext):
        super().__init__()
        self.plugin = plugin
        self.ctx = ctx

        self.status = QLabel()
        palette = self.status.palette()
        palette.setColor(self.status.foregroundRole(), theme.TEXT_DIM)
        self.status.setPalette(palette)
        hint = QLabel("Startet alle aktiven Netzwerkadapter neu. Windows fragt nach Administratorrechten.")
        hint.setWordWrap(True)
        hint.setPalette(palette)

        self.button = Button("Netzwerk neu starten", primary=True)
        self.button.clicked.connect(lambda: plugin.restart(ctx))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.status)
        layout.addWidget(hint)
        layout.addWidget(self.button)
        layout.addStretch(1)

        ctx.changed.connect(self._update)
        self._update()

    def _update(self) -> None:
        self.status.setText(self.plugin.tile_subtitle(self.ctx))
        self.button.setEnabled(not self.plugin.running)


PLUGIN = NetworkPlugin()
