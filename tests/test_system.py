import sys
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from conftest import wait
from matcontrol import sysstats
from matcontrol.config import Config
from matcontrol.plugin_base import Plugin, PluginContext
from matcontrol.plugins import system
from matcontrol.window import COLUMNS, MainWindow, place_tiles

GB = 1024**3


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def memory(used_gb, total_gb):
    return SimpleNamespace(used=int(used_gb * GB), total=int(total_gb * GB), percent=100.0 * used_gb / total_gb)


class FakeSystem:
    """Stands in for psutil: CPU share, RAM and network counters that the test sets."""

    def __init__(self):
        self.cpu = 25.0
        self.mem = memory(4.0, 16.0)
        self.net = (1000, 500)
        self.now = 0.0

    def sampler(self):
        return sysstats.Sampler(
            read_net=lambda: self.net,
            cpu=lambda: self.cpu,
            memory=lambda: self.mem,
            clock=lambda: self.now,
        )


def test_virtual_adapters_are_not_counted(monkeypatch):
    counters = {
        "Ethernet": SimpleNamespace(bytes_recv=1000, bytes_sent=100),
        "WLAN": SimpleNamespace(bytes_recv=2000, bytes_sent=200),
        "Loopback Pseudo-Interface 1": SimpleNamespace(bytes_recv=9999, bytes_sent=9999),
        "vEthernet (WSL)": SimpleNamespace(bytes_recv=7777, bytes_sent=7777),
    }
    monkeypatch.setattr(sysstats.psutil, "net_io_counters", lambda pernic: counters)
    assert sysstats.read_totals() == (3000, 300)


@pytest.mark.parametrize(
    ("value", "text"),
    [(0, "0 B/s"), (812, "812 B/s"), (1500, "1.5 KB/s"), (2_500_000, "2.5 MB/s"), (3e9, "3.0 GB/s")],
)
def test_format_rate(value, text):
    assert sysstats.format_rate(value) == text


def test_sampler_reports_usage_since_last_call():
    fake = FakeSystem()
    sampler = fake.sampler()  # baseline at t=0
    fake.cpu, fake.mem, fake.net, fake.now = 40.0, memory(12.0, 16.0), (3000, 1500), 2.0
    stats = sampler.sample()
    assert stats.cpu_percent == 40.0
    assert stats.ram_used_gb == pytest.approx(12.0) and stats.ram_total_gb == pytest.approx(16.0)
    assert stats.ram_percent == pytest.approx(75.0)
    assert stats.rx_bytes_per_s == pytest.approx(1000.0) and stats.tx_bytes_per_s == pytest.approx(500.0)


class Normal(Plugin):
    def __init__(self, plugin_id):
        self.id, self.name = plugin_id, plugin_id

    def create_widget(self, ctx):
        raise NotImplementedError


def test_stats_tile_takes_the_top_right_corner_and_others_flow_around_it():
    big = system.SystemPlugin()
    others = [Normal("a"), Normal("b"), Normal("c"), Normal("d")]
    placed = place_tiles([*others, big])  # order in the list must not matter for the pinned tile
    assert placed[big.id] == (0, COLUMNS - 2)
    assert placed["a"] == (0, 0) and placed["b"] == (1, 0)
    assert placed["c"] == (2, 0) and placed["d"] == (2, 2)  # below the big tile the row is free again


def test_pinned_tile_never_overlaps_others():
    plugins = [Normal(str(i)) for i in range(6)] + [system.SystemPlugin()]
    placed = place_tiles(plugins)
    cells = set()
    for plugin in plugins:
        width, height = plugin.tile_cells
        row, column = placed[plugin.id]
        mine = {(r, c) for r in range(row, row + height) for c in range(column, column + width)}
        assert not mine & cells
        cells |= mine


def test_click_launches_the_task_manager_and_closes_the_popup(qapp, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(system, "find_monitor", lambda: "C:/Windows/System32/taskmgr.exe")
    monkeypatch.setattr(system, "start_detached", lambda program: launched.append(program) or True)
    ctx = PluginContext(Config(tmp_path / "c.json"), "system")
    closed = []
    ctx.close_requested.connect(lambda: closed.append(1))
    system.SystemPlugin().tile_clicked(ctx)
    assert launched == ["C:/Windows/System32/taskmgr.exe"] and closed == [1]


def test_click_without_a_monitor_keeps_the_popup_open(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(system, "find_monitor", lambda: None)
    ctx = PluginContext(Config(tmp_path / "c.json"), "system")
    closed = []
    ctx.close_requested.connect(lambda: closed.append(1))
    system.SystemPlugin().tile_clicked(ctx)
    assert closed == []


def test_window_has_no_detail_page_for_the_stats_tile_and_click_launches(qapp, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(system, "find_monitor", lambda: "C:/monitor.exe")
    monkeypatch.setattr(system, "start_detached", lambda program: launched.append(program) or True)
    window = MainWindow(Config(tmp_path / "c.json"), [system.PLUGIN], [], popup=False)
    assert "system" not in window.pages and window.stack.count() == 1
    window.tiles["system"].opened.emit()
    assert launched == ["C:/monitor.exe"] and window.stack.currentIndex() == 0


def test_stats_tile_updates_while_visible(qapp):
    fake = FakeSystem()
    tile = system.SystemStatsTile(fake.sampler())
    tile.show()
    fake.cpu, fake.mem, fake.net, fake.now = 55.0, memory(11.4, 15.3), (5000, 4000), 1.0
    wait(1300)
    assert tile.cpu.right.text() == "55 %"
    assert tile.ram.right.text().startswith("11.4 / 15.3")
    assert tile.net.left.text().startswith("↓") and tile.net.right.text().startswith("↑")
    tile.hide()
    assert not tile.timer.isActive()


def test_changing_numbers_never_change_the_grid_widths(qapp, tmp_path):
    """Regression: the net text length used to resize the tiles every second."""
    audio = Normal("audio")
    audio.has_detail = False  # Normal has no detail page
    window = MainWindow(Config(tmp_path / "c.json"), [system.SystemPlugin(), audio], [], popup=True)
    window.show()
    wait(200)
    tile = window.tiles["system"].findChild(system.SystemStatsTile)
    widths = lambda: (window.tiles["audio"].width(), window.tiles["system"].width())  # noqa: E731
    small = sysstats.Stats(1.0, 1.0, 16.0, 6.0, 0.0, 0.0)
    huge = sysstats.Stats(100.0, 15.9, 16.0, 99.0, 987_654_321.0, 123_456_789.0)
    tile.show_stats(small)
    wait(100)
    before = widths()
    tile.show_stats(huge)
    wait(100)
    assert widths() == before
