import base64
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from conftest import wait
from matcontrol import network
from matcontrol.config import Config
from matcontrol.plugin_base import PluginContext
from matcontrol.plugins import network as network_plugin


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def interfaces(**up):
    """psutil-like data: name -> (is up, IPv4 address or None)."""
    stats, addresses = {}, {}
    for name, (is_up, ip) in up.items():
        stats[name] = SimpleNamespace(isup=is_up)
        if ip:
            addresses[name] = [SimpleNamespace(family=network.socket.AF_INET, address=ip)]
    return stats, addresses


def set_interfaces(monkeypatch, **up):
    stats, addresses = interfaces(**up)
    monkeypatch.setattr(network.psutil, "net_if_stats", lambda: stats)
    monkeypatch.setattr(network.psutil, "net_if_addrs", lambda: addresses)


def test_describe_state():
    assert network.describe_state("connected") == "Verbunden"
    assert network.describe_state("disconnected\n") == "Getrennt"
    assert network.describe_state("") == "Unbekannt"
    assert network.describe_state("weird") == "Weird"


def test_connected_needs_an_up_interface_with_an_address(monkeypatch):
    set_interfaces(monkeypatch, **{"Wi-Fi": (True, "192.168.1.20"), "Loopback": (True, "127.0.0.1")})
    assert network.current_state() == "connected"


def test_disconnected_without_address_or_when_down(monkeypatch):
    set_interfaces(monkeypatch, **{"Ethernet": (True, None), "Wi-Fi": (False, "192.168.1.20")})
    assert network.current_state() == "disconnected"
    set_interfaces(monkeypatch, **{"Ethernet": (True, "169.254.3.4"), "Loopback": (True, "127.0.0.1")})
    assert network.current_state() == "disconnected"  # self-assigned address: no real connection


def test_elevated_command_carries_the_script_encoded(monkeypatch):
    command = network.elevated_command("echo hi")
    encoded = re.search(r"'-EncodedCommand', '([A-Za-z0-9+/=]+)'", command).group(1)
    assert base64.b64decode(encoded).decode("utf-16-le") == "echo hi"
    assert f"exit {network.CANCELLED}" in command  # dismissed UAC dialog has its own exit code


def test_restart_returns_the_exit_code(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 7, "", "")

    monkeypatch.setattr(network.subprocess, "run", fake_run)
    assert network.restart_adapters() == 7
    assert seen["argv"][0] == "powershell.exe" and "-Command" in seen["argv"]


def slow(code, seconds):
    """A stand-in for restart_adapters that takes a while (runs in a worker thread: no Qt calls)."""

    def run():
        time.sleep(seconds)
        return code

    return run


def make_plugin(tmp_path, monkeypatch, state="connected"):
    monkeypatch.setattr(network, "current_state", lambda: state)
    return network_plugin.NetworkPlugin(), PluginContext(Config(tmp_path / "c.json"), "network")


def test_tile_shows_connection_state(qapp, tmp_path, monkeypatch):
    plugin, ctx = make_plugin(tmp_path, monkeypatch, state="disconnected")
    assert plugin.tile_active(ctx) is False
    wait(150)
    assert plugin.tile_subtitle(ctx) == "Getrennt"


def test_tile_reports_unreadable_state(qapp, tmp_path, monkeypatch):
    def broken():
        raise RuntimeError("weg")

    monkeypatch.setattr(network, "current_state", broken)
    plugin, ctx = network_plugin.NetworkPlugin(), PluginContext(Config(tmp_path / "c.json"), "network")
    plugin.tile_active(ctx)
    wait(150)
    assert plugin.tile_subtitle(ctx) == "Netzwerk nicht erreichbar"


def test_restart_is_active_until_done(qapp, tmp_path, monkeypatch):
    plugin, ctx = make_plugin(tmp_path, monkeypatch)
    monkeypatch.setattr(network, "restart_adapters", slow(0, 0.3))
    plugin.toggle(ctx)
    assert plugin.tile_active(ctx) is True
    assert plugin.tile_subtitle(ctx) == "Wird neu gestartet …"
    wait(700)
    assert plugin.tile_active(ctx) is False
    assert plugin.last_result is None and plugin.tile_subtitle(ctx) == "Verbunden"


def test_second_restart_is_ignored_while_running(qapp, tmp_path, monkeypatch):
    calls = []
    plugin, ctx = make_plugin(tmp_path, monkeypatch)
    def counted():
        calls.append(1)
        return slow(0, 0.2)()

    monkeypatch.setattr(network, "restart_adapters", counted)
    plugin.toggle(ctx)
    plugin.toggle(ctx)
    wait(500)
    assert calls == [1]


@pytest.mark.parametrize(
    ("code", "text"),
    [(5, "Fehlgeschlagen (Code 5)"), (network.CANCELLED, "Abgebrochen")],
)
def test_failed_and_cancelled_restart_are_reported(qapp, tmp_path, monkeypatch, code, text):
    plugin, ctx = make_plugin(tmp_path, monkeypatch)
    monkeypatch.setattr(network, "restart_adapters", lambda: code)
    plugin.toggle(ctx)
    wait(400)
    assert plugin.tile_subtitle(ctx) == text


def test_successful_restart_clears_an_earlier_error(qapp, tmp_path, monkeypatch):
    plugin, ctx = make_plugin(tmp_path, monkeypatch)
    plugin.last_result = "Fehlgeschlagen (Code 5)"
    monkeypatch.setattr(network, "restart_adapters", lambda: 0)
    plugin.toggle(ctx)
    wait(300)
    assert plugin.last_result is None


def test_detail_page_button_restarts(qapp, tmp_path, monkeypatch):
    plugin, ctx = make_plugin(tmp_path, monkeypatch)
    monkeypatch.setattr(network, "restart_adapters", slow(0, 0.1))
    page = plugin.create_widget(ctx)
    page.show()
    page.button.click()
    assert not page.button.isEnabled()
    wait(400)
    assert page.button.isEnabled()
