"""Audio Split: play the sound of the default output on other outputs too, each with its own delay.

Tile: on/off and status. Detail page: choose the other outputs (switch), the volume of each copy
(slider) and its delay in ms (slider), so devices with different latency, e.g. wired vs. Bluetooth,
play in sync. The default output plays directly and is not listed. See audio_backend.py.
"""

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from .. import audio_backend as audio
from .. import theme
from ..plugin_base import Plugin, PluginContext
from ..tasks import run_in_thread
from ..widgets import Slider, Switch

STALE_S = 2.0  # tile state older than this is refreshed in the background
POLL_MS = 1500  # detail page: pick up devices that appear or disappear
DELAY_SETTLE_MS = 300  # apply a delay change this long after the last slider move (it rebuilds the copies)
DELAY_STEP_MS = 5


def start_split(split: audio.Split, delays: dict[str, int], gains: dict[str, float]) -> None:
    """Blocking; runs in a worker thread. The source is the default output as it is right now."""
    current = audio.snapshot()
    if current.default is None:
        raise audio.AudioError("Kein Standardgerät gefunden")
    delays = {d: ms for d, ms in delays.items() if d != current.default.id}  # it plays directly already
    if not delays:
        raise audio.AudioError("Kein weiteres Gerät gewählt")
    split.start(current.default.id, delays, gains)


class AudioSplitPlugin(Plugin):
    id = "audiosplit"
    name = "Audio Split"
    icon = "speakers"
    order = 10

    def __init__(self) -> None:
        self.snapshot: audio.Snapshot | None = None
        self.error: str | None = None
        self.split = audio.Split()
        self._fetched_at = 0.0
        self._fetching = False
        self._busy = False
        self._target = False
        self._dirty = False  # the selection changed while busy: re-apply afterwards

    # settings and device state

    def selected(self, ctx: PluginContext) -> list[str]:
        return list(ctx.settings.get("selected", []))

    def delay_of(self, ctx: PluginContext, device_id: str) -> int:
        return int(ctx.settings.get("delays", {}).get(device_id, 0))

    def volume_of(self, ctx: PluginContext, device_id: str) -> float:
        return float(ctx.settings.get("volumes", {}).get(device_id, 1.0))

    def copies(self, ctx: PluginContext) -> list[audio.Device]:
        """The selected outputs that exist right now, without the default output (it plays directly)."""
        if self.snapshot is None:
            return []
        default = self.snapshot.default.id if self.snapshot.default else None
        selected = set(self.selected(ctx))
        return [d for d in self.snapshot.outputs if d.id in selected and d.id != default]

    def refresh(self, ctx: PluginContext) -> None:
        """Read the devices in the background; notifies when something changed."""
        if self._fetching:
            return
        self._fetching = True
        run_in_thread(audio.snapshot, lambda result, error: self.on_snapshot(ctx, result, error))

    def on_snapshot(self, ctx: PluginContext, result: audio.Snapshot | None, error: Exception | None) -> None:
        self._fetching = False
        self._fetched_at = time.monotonic()
        before = (self.snapshot, self.error)
        if error is not None:
            self.error = str(error)
        else:
            self.snapshot, self.error = result, None
        if (self.snapshot, self.error) != before:
            ctx.notify_changed()
        default = self.snapshot.default.id if self.snapshot and self.snapshot.default else None
        if self.split.running and default and default != self.split.source_id and not self._busy:
            self._reapply(ctx)  # the default output changed: move the split to the new one

    # tile

    def tile_active(self, ctx: PluginContext) -> bool | None:
        if time.monotonic() - self._fetched_at > STALE_S:
            self.refresh(ctx)
        return self._target if self._busy else self.split.running

    def tile_subtitle(self, ctx: PluginContext) -> str:
        if self._busy:
            return "Wird umgeschaltet …"
        if self.error or self.split.error:
            return "Audio nicht verfügbar"
        count = len(self.copies(ctx))
        if self.split.running:
            return f"Aktiv: Standard + {count} {'Gerät' if count == 1 else 'Geräte'}"
        if count == 0:
            return "Gerät wählen"
        return f"Aus · {count} {'Gerät' if count == 1 else 'Geräte'} gewählt"

    def toggle(self, ctx: PluginContext) -> None:
        if self._busy:
            return
        if not self.split.running and not self.copies(ctx):
            return  # the detail page explains what is missing
        self._apply(ctx, target=not self.split.running)

    # actions

    def set_selected(self, ctx: PluginContext, device_id: str, on: bool) -> None:
        names = [n for n in self.selected(ctx) if n != device_id]
        if on:
            names.append(device_id)
        ctx.settings["selected"] = names
        ctx.save()
        ctx.notify_changed()
        if self.split.running:
            self._reapply_or_mark(ctx)

    def set_delay(self, ctx: PluginContext, device_id: str, delay_ms: int) -> None:
        ctx.settings.setdefault("delays", {})[device_id] = delay_ms
        ctx.save()
        if self.split.running and device_id in {d.id for d in self.copies(ctx)}:
            self._reapply_or_mark(ctx)

    def set_volume(self, ctx: PluginContext, device_id: str, volume: float) -> None:
        ctx.settings.setdefault("volumes", {})[device_id] = round(volume, 2)
        ctx.save()
        self.split.set_gain(device_id, volume)  # live, no rebuild

    def _reapply_or_mark(self, ctx: PluginContext) -> None:
        if self._busy:
            self._dirty = True
        else:
            self._reapply(ctx)

    def _reapply(self, ctx: PluginContext) -> None:
        """Rebuild the split with the current selection, or stop it when no copy is left."""
        self._apply(ctx, target=bool(self.copies(ctx)))

    def _apply(self, ctx: PluginContext, target: bool) -> None:
        self._busy = True
        self._target = target
        ctx.notify_changed()
        if target:
            copies = self.copies(ctx)
            delays = {d.id: self.delay_of(ctx, d.id) for d in copies}
            gains = {d.id: self.volume_of(ctx, d.id) for d in copies}
            run_in_thread(start_split, lambda r, e: self._applied(ctx, e), self.split, delays, gains)
        else:
            run_in_thread(self.split.stop, lambda r, e: self._applied(ctx, e))

    def _applied(self, ctx: PluginContext, error: Exception | None) -> None:
        self._busy = False
        self.error = str(error) if error is not None else None
        if self._dirty:
            self._dirty = False
            self._reapply(ctx)
            return
        self._fetched_at = 0.0
        self.refresh(ctx)
        ctx.notify_changed()

    # detail page

    def create_widget(self, ctx: PluginContext) -> QWidget:
        return AudioSplitPage(self, ctx)


class DeviceRow(QFrame):
    """One copy target: name + switch on top, volume and delay sliders below."""

    def __init__(self, device: audio.Device, selected: bool, delay_ms: int, volume: float):
        super().__init__()
        self.device_id = device.id
        self.setMinimumHeight(128)

        title = QLabel(device.name)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        font = title.font()
        font.setBold(True)
        title.setFont(font)

        self.switch = Switch()
        self.switch.setChecked(selected)
        palette = title.palette()
        palette.setColor(title.foregroundRole(), theme.TEXT_DIM)

        self.slider = Slider()
        self.slider.setValue(round(max(0.0, min(1.0, volume)) * 100))
        self.percent = QLabel(f"{self.slider.value()}%")
        self.percent.setFixedWidth(56)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.percent.setPalette(palette)
        self.slider.valueChanged.connect(lambda v: self.percent.setText(f"{v}%"))

        self.delay_slider = Slider()
        self.delay_slider.setRange(0, audio.MAX_DELAY_MS)
        self.delay_slider.setSingleStep(DELAY_STEP_MS)
        self.delay_slider.setValue(delay_ms)
        self.delay_value = QLabel(f"{delay_ms} ms")
        self.delay_value.setFixedWidth(56)
        self.delay_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.delay_value.setPalette(palette)
        self.delay_slider.valueChanged.connect(lambda v: self.delay_value.setText(f"{v} ms"))
        volume_title = QLabel("Lautstärke")
        volume_title.setPalette(palette)
        volume_title.setFixedWidth(80)
        delay_title = QLabel("Verzögerung")
        delay_title.setPalette(palette)
        delay_title.setFixedWidth(80)

        top = QHBoxLayout()
        top.addWidget(title, 1)
        top.addWidget(self.switch)
        volume = QHBoxLayout()
        volume.addWidget(volume_title)
        volume.addWidget(self.slider, 1)
        volume.addWidget(self.percent)
        delay = QHBoxLayout()
        delay.addWidget(delay_title)
        delay.addWidget(self.delay_slider, 1)
        delay.addWidget(self.delay_value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)
        layout.addLayout(top)
        layout.addLayout(volume)
        layout.addLayout(delay)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.SURFACE)
        p.drawRoundedRect(QRectF(self.rect()), 14, 14)

    def sizeHint(self) -> QSize:
        return QSize(300, 128)


class AudioSplitPage(QWidget):
    def __init__(self, plugin: AudioSplitPlugin, ctx: PluginContext):
        super().__init__()
        self.plugin = plugin
        self.ctx = ctx
        self.rows: dict[str, DeviceRow] = {}
        self._keys: tuple[str, ...] | None = None
        self._delay_pending: dict[str, int] = {}
        self._fetching = False

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        palette = self.hint.palette()
        palette.setColor(self.hint.foregroundRole(), theme.TEXT_DIM)
        self.hint.setPalette(palette)

        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(8)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.addLayout(self.list_layout)
        container_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # wheel scrolling only
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(container)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.hint)
        layout.addWidget(scroll, 1)

        self.delay_timer = QTimer(self)
        self.delay_timer.setSingleShot(True)
        self.delay_timer.setInterval(DELAY_SETTLE_MS)
        self.delay_timer.timeout.connect(self._flush_delays)
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_MS)
        self.poll_timer.timeout.connect(lambda: self.plugin.refresh(self.ctx))
        ctx.changed.connect(self._sync)
        self._sync()

    def showEvent(self, event) -> None:
        self.plugin.refresh(self.ctx)
        self.poll_timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.poll_timer.stop()
        super().hideEvent(event)

    def _sync(self) -> None:
        snapshot = self.plugin.snapshot
        default = snapshot.default if snapshot else None
        devices = [d for d in snapshot.outputs if default is None or d.id != default.id] if snapshot else []
        keys = tuple(d.id for d in devices)
        if keys != self._keys:
            self._rebuild(devices)
        else:
            selected = set(self.plugin.selected(self.ctx))
            for device_id, row in self.rows.items():
                row.switch.setChecked(device_id in selected)
        self._update_hint()

    def _rebuild(self, devices) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.rows.clear()
        self._keys = tuple(d.id for d in devices)
        selected = set(self.plugin.selected(self.ctx))
        for device in devices:
            row = DeviceRow(
                device,
                device.id in selected,
                self.plugin.delay_of(self.ctx, device.id),
                self.plugin.volume_of(self.ctx, device.id),
            )
            row.switch.clicked.connect(lambda checked, d=device.id: self.plugin.set_selected(self.ctx, d, checked))
            row.slider.user_changed.connect(lambda value, d=device.id: self.plugin.set_volume(self.ctx, d, value / 100))
            row.delay_slider.user_changed.connect(lambda value, d=device.id: self._delay_changed(d, value))
            self.list_layout.addWidget(row)
            self.rows[device.id] = row

    def _update_hint(self) -> None:
        plugin = self.plugin
        snapshot = plugin.snapshot
        if plugin.error:
            text = f"Audio nicht erreichbar: {plugin.error}"
        elif plugin.split.error:
            text = f"Audio-Ausgabe gestoppt: {plugin.split.error}"
        elif snapshot and not snapshot.outputs:
            text = "Keine Ausgabegeräte gefunden."
        elif snapshot and snapshot.default:
            text = f"Standard: {snapshot.default.name} spielt direkt. Wähle die Geräte, die zusätzlich spielen sollen."
        else:
            text = ""
        self.hint.setText(text)
        self.hint.setVisible(bool(text))

    def _delay_changed(self, device_id: str, value: int) -> None:
        self._delay_pending[device_id] = value
        self.delay_timer.start()  # restarts: applies once the slider stopped moving

    def _flush_delays(self) -> None:
        pending, self._delay_pending = self._delay_pending, {}
        for device_id, value in pending.items():
            self.plugin.set_delay(self.ctx, device_id, value)


PLUGIN = AudioSplitPlugin()
