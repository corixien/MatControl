import sys
import threading
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from conftest import wait
from matcontrol import audio_backend as audio
from matcontrol.config import Config
from matcontrol.plugin_base import PluginContext
from matcontrol.plugins import audiosplit

DEFAULT, B, C = "speaker-default", "speaker-b", "speaker-c"
LOOPBACK = 10  # index of the loopback device of the default output
SAMPLE = 0.5  # what the fake loopback delivers


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


class FakePyAudio:
    """Just enough of PyAudioWPatch: three WASAPI outputs, a loopback of the default output, one MME device.
    Streams count their blocks; output streams remember what they were given."""

    WASAPI, MME = 0, 1

    def __init__(self):
        self.devices = [
            {"name": DEFAULT, "hostApi": self.WASAPI, "maxInputChannels": 0, "maxOutputChannels": 2, "defaultSampleRate": 44100.0},
            {"name": B, "hostApi": self.WASAPI, "maxInputChannels": 0, "maxOutputChannels": 2, "defaultSampleRate": 48000.0},
            {"name": C, "hostApi": self.WASAPI, "maxInputChannels": 0, "maxOutputChannels": 2, "defaultSampleRate": 48000.0},
            {"name": "old driver", "hostApi": self.MME, "maxInputChannels": 0, "maxOutputChannels": 2, "defaultSampleRate": 48000.0},
            {"name": f"{DEFAULT} [Loopback]", "hostApi": self.WASAPI, "maxInputChannels": 2, "maxOutputChannels": 0,
             "defaultSampleRate": 44100.0, "isLoopbackDevice": True},
        ]
        self.default = 0
        self.blocks = 0  # loopback blocks captured so far
        self.writes: dict[int, list[tuple[int, np.ndarray]]] = {}
        self.fail = set()  # device indexes that cannot be opened

    def set_default(self, name):
        self.default = next(i for i, d in enumerate(self.devices) if d["name"] == name)

    def get_host_api_info_by_type(self, api):
        return {"index": self.WASAPI, "defaultOutputDevice": self.default}

    def get_device_count(self):
        return len(self.devices)

    def get_device_info_by_index(self, index):
        return dict(self.devices[index], index=index)

    def get_wasapi_loopback_analogue_by_index(self, index):
        return dict(self.devices[4], index=LOOPBACK)  # the loopback of the default output, whichever it is

    def open(self, **kwargs):
        index = kwargs["input_device_index"] if kwargs.get("input") else kwargs["output_device_index"]
        if index in self.fail:
            raise OSError("device unplugged")
        return FakeStream(self, kwargs)


class FakeStream:
    def __init__(self, pa, kwargs):
        self.pa = pa
        self.is_input = bool(kwargs.get("input"))
        self.index = kwargs["input_device_index"] if self.is_input else kwargs["output_device_index"]
        self.frames = kwargs["frames_per_buffer"]

    def read(self, frames, exception_on_overflow=False):
        time.sleep(0.002)
        self.pa.blocks += 1
        return np.full(frames * 2, SAMPLE, dtype=np.float32).tobytes()

    def write(self, data):
        time.sleep(0.002)
        samples = np.frombuffer(data, dtype=np.float32)
        self.pa.writes.setdefault(self.index, []).append((self.pa.blocks, samples))

    def close(self):
        pass


@pytest.fixture(autouse=True)
def fake_audio(monkeypatch):
    """Every test gets the fake audio system: no test may touch the real sound devices."""
    fake = FakePyAudio()
    monkeypatch.setattr(audio, "_instance", lambda: fake)
    return fake


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        wait(10)
    return predicate()


def played(fake, name):
    index = next(i for i, d in enumerate(fake.devices) if d["name"] == name)
    return fake.writes.get(index, [])


def test_delay_is_converted_to_blocks_and_clamped():
    assert audio.delay_blocks(0) == 0
    assert audio.delay_blocks(100) == 10  # 100 ms at 10 ms per block
    assert audio.delay_blocks(-5) == 0
    assert audio.delay_blocks(99999) == audio.delay_blocks(audio.MAX_DELAY_MS)


def test_snapshot_lists_wasapi_outputs_only_and_the_default(fake_audio):
    snap = audio.snapshot()
    assert [d.id for d in snap.outputs] == [DEFAULT, B, C]
    assert snap.default == audio.Device(DEFAULT, DEFAULT)
    fake_audio.set_default(B)
    assert audio.snapshot().default.id == B


def test_identical_device_names_get_unique_ids(fake_audio):
    fake_audio.devices.append(dict(fake_audio.devices[1]))  # a second identical device
    ids = [d.id for d in audio.snapshot().outputs]
    assert ids[1] == B and ids[-1] == f"{B} #2"


def test_resampler_keeps_the_level_and_the_length():
    resampler = audio.Resampler(44100, 48000)
    total = 0
    for _ in range(20):
        out = resampler.process(np.full((441, 2), 0.5, dtype=np.float32))
        assert np.allclose(out, 0.5)
        total += len(out)
    assert abs(total - 20 * 441 * 48000 / 44100) <= 2
    same = audio.Resampler(48000, 48000)
    block = np.ones((480, 2), dtype=np.float32)
    assert same.process(block) is block


def test_split_copies_the_default_output_with_its_gain(fake_audio):
    split = audio.Split()
    split.start(DEFAULT, {B: 0}, {B: 0.5})
    assert split.running and split.source_id == DEFAULT
    assert wait_until(lambda: len(played(fake_audio, B)) > 5)
    split.stop()
    assert not split.running and split.error is None
    assert np.allclose(played(fake_audio, B)[0][1], 0.25)  # 0.5 captured at gain 0.5


def test_gain_changes_apply_live(fake_audio):
    split = audio.Split()
    split.start(DEFAULT, {B: 0}, {B: 1.0})
    assert wait_until(lambda: len(played(fake_audio, B)) > 2)
    split.set_gain(B, 0.2)
    count = len(played(fake_audio, B))
    assert wait_until(lambda: len(played(fake_audio, B)) > count + 3)
    split.stop()
    assert np.allclose(played(fake_audio, B)[-1][1], 0.1)


def test_delayed_output_plays_audio_captured_earlier(fake_audio):
    split = audio.Split()
    split.start(DEFAULT, {B: 0, C: 200}, {})  # C is 200 ms behind
    assert wait_until(lambda: len(played(fake_audio, C)) > 3)
    split.stop()
    first_b = played(fake_audio, B)[0][0]  # loopback blocks captured when B played its first block
    first_c = played(fake_audio, C)[0][0]
    assert first_c - first_b >= audio.delay_blocks(200) - 5


def test_keep_alive_plays_silence_on_the_default_output(fake_audio):
    split = audio.Split()
    split.start(DEFAULT, {B: 0}, {})
    assert wait_until(lambda: len(played(fake_audio, DEFAULT)) > 2)
    split.stop()
    assert all(not samples.any() for _, samples in played(fake_audio, DEFAULT))


def test_stop_without_start_and_restart_are_harmless(fake_audio):
    split = audio.Split()
    split.stop()
    split.start(DEFAULT, {B: 0}, {})
    split.start(DEFAULT, {C: 0}, {})  # rebuilds
    assert split.running
    split.stop()
    assert not split.running


def test_start_needs_an_output():
    with pytest.raises(audio.AudioError):
        audio.Split().start(DEFAULT, {}, {})


def test_start_refuses_a_source_that_is_not_the_default(fake_audio):
    with pytest.raises(audio.AudioError, match="Standardgerät"):
        audio.Split().start(B, {C: 0}, {})


def test_unplugged_output_stops_the_split_with_an_error(fake_audio):
    fake_audio.fail.add(1)  # B
    split = audio.Split()
    split.start(DEFAULT, {B: 0}, {})
    assert wait_until(lambda: not split.running)
    assert "unplugged" in split.error
    split.stop()


def test_audio_system_error_becomes_audio_error(monkeypatch):
    def broken():
        raise OSError("no audio service")

    monkeypatch.setattr(audio, "_instance", broken)
    with pytest.raises(audio.AudioError, match="no audio service"):
        audio.snapshot()


# plugin

def make_plugin(tmp_path, monkeypatch, default=DEFAULT, outputs=(DEFAULT, B, C)):
    state = {"snap": audio.Snapshot(tuple(audio.Device(d, d) for d in outputs), audio.Device(default, default))}
    monkeypatch.setattr(audio, "snapshot", lambda: state["snap"])
    plugin = audiosplit.AudioSplitPlugin()
    ctx = PluginContext(Config(tmp_path / "c.json"), "audiosplit")
    plugin.refresh(ctx)
    wait(150)
    return plugin, ctx, state


def test_copies_exclude_the_default_output_and_unknown_devices(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, DEFAULT, True)
    plugin.set_selected(ctx, "gone", True)
    plugin.set_selected(ctx, B, True)
    assert [d.id for d in plugin.copies(ctx)] == [B]


def test_toggle_needs_a_copy_before_it_switches_on(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    plugin.toggle(ctx)
    wait(100)
    assert not plugin.split.running
    assert plugin.tile_subtitle(ctx) == "Gerät wählen"


def test_toggle_on_and_off(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, B, True)
    plugin.toggle(ctx)
    assert plugin.tile_active(ctx) is True  # optimistic while the worker runs
    wait(300)
    assert plugin.split.running and plugin.split.source_id == DEFAULT
    assert plugin.tile_subtitle(ctx) == "Aktiv: Standard + 1 Gerät"
    plugin.toggle(ctx)
    assert wait_until(lambda: not plugin.split.running)
    assert plugin.tile_active(ctx) is False


def test_selection_change_while_on_rebuilds_or_stops(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, B, True)
    plugin.toggle(ctx)
    wait(300)
    plugin.set_selected(ctx, C, True)
    assert wait_until(lambda: plugin.split.running and {d.id for d in plugin.copies(ctx)} == {B, C})
    plugin.set_selected(ctx, B, False)
    plugin.set_selected(ctx, C, False)
    assert wait_until(lambda: not plugin.split.running)


def test_delay_and_volume_are_stored_and_used(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, B, True)
    plugin.set_delay(ctx, B, 140)
    plugin.set_volume(ctx, B, 0.3)
    plugin.toggle(ctx)
    wait(300)
    assert ctx.settings["delays"][B] == 140 and ctx.settings["volumes"][B] == 0.3
    assert plugin.split._gains[B] == pytest.approx(0.3)
    plugin.set_delay(ctx, B, 60)  # running: applied by rebuilding the copy
    assert wait_until(lambda: plugin.split.running)
    assert ctx.settings["delays"][B] == 60
    plugin.toggle(ctx)
    wait(200)


def test_default_output_change_moves_the_split(qapp, tmp_path, monkeypatch, fake_audio):
    plugin, ctx, state = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, B, True)
    plugin.set_selected(ctx, C, True)
    plugin.toggle(ctx)
    wait(300)
    fake_audio.set_default(B)  # the user changed the default output in Windows
    state["snap"] = audio.Snapshot(state["snap"].outputs, audio.Device(B, B))
    plugin.refresh(ctx)
    assert wait_until(lambda: plugin.split.running and plugin.split.source_id == B)
    assert [d.id for d in plugin.copies(ctx)] == [C]  # B is the default now, so it is no copy target any more
    plugin.toggle(ctx)
    wait(200)


def test_losing_all_copies_stops_the_split(qapp, tmp_path, monkeypatch, fake_audio):
    plugin, ctx, state = make_plugin(tmp_path, monkeypatch)
    plugin.set_selected(ctx, B, True)
    plugin.toggle(ctx)
    wait(300)
    fake_audio.set_default(B)
    state["snap"] = audio.Snapshot(state["snap"].outputs, audio.Device(B, B))  # the only copy became default
    plugin.refresh(ctx)
    wait(400)
    assert not plugin.split.running
    assert plugin.tile_subtitle(ctx) == "Gerät wählen"


def test_detail_page_lists_all_but_the_default_output(qapp, tmp_path, monkeypatch):
    plugin, ctx, _ = make_plugin(tmp_path, monkeypatch)
    page = plugin.create_widget(ctx)
    page.show()
    wait(200)
    assert list(page.rows) == [B, C]
    page.rows[B].switch.click()
    assert B in plugin.selected(ctx)
    page.rows[B].slider.user_changed.emit(40)
    assert ctx.settings["volumes"][B] == 0.4
    page.rows[C].delay_slider.user_changed.emit(30)
    page.rows[C].delay_slider.user_changed.emit(45)
    assert "delays" not in ctx.settings  # debounced
    wait(500)
    assert ctx.settings["delays"][C] == 45
    page.hide()

