"""Windows audio for Audio Split (WASAPI through PyAudioWPatch).

The sound of the default output is captured as a WASAPI loopback. That output keeps playing
directly, as usual. Every other selected output gets a copy of the same sound, delayed by its own
amount, so devices with different latency (wired vs. Bluetooth) can be lined up. No virtual device
and no change of the Windows default output is needed.

Windows delivers loopback audio only while the default output plays something, so a silent stream
keeps it running. Each output has its own thread and queue; the queue of a delayed output is filled
first and only played once it holds the delay.
"""

import queue
import threading
import time
from dataclasses import dataclass

import numpy as np
import pyaudiowpatch as pa

CHANNELS = 2
BLOCK_MS = 10  # audio moves in blocks of 10 ms
MAX_DELAY_MS = 600
SLACK_BLOCKS = 3  # buffered beyond the delay (30 ms); older audio is dropped so the lag stays bounded
IDLE_S = 0.1  # a copy plays silence after this long without new audio
POLL_S = 0.005
JOIN_S = 2.0

_lock = threading.Lock()  # opening streams and listing devices: PortAudio calls are made one at a time
_audio: pa.PyAudio | None = None


class AudioError(Exception):
    """Audio system unreachable or an operation failed. The message is shown to the user."""


@dataclass(frozen=True)
class Device:
    id: str  # the device name, unique on this system (identical devices get a suffix); kept in the settings
    name: str


@dataclass(frozen=True)
class Snapshot:
    outputs: tuple[Device, ...]  # all WASAPI output devices
    default: Device | None  # the default output: its sound is the source of the split


@dataclass(frozen=True)
class _Port:
    key: str
    index: int  # PortAudio device index
    rate: int
    channels: int  # 1 or 2


def _instance() -> pa.PyAudio:
    global _audio
    if _audio is None:
        _audio = pa.PyAudio()
    return _audio


def _output_infos(audio: pa.PyAudio) -> list[tuple[str, int, dict]]:
    """(id, device index, device info) of every WASAPI output."""
    api = audio.get_host_api_info_by_type(pa.paWASAPI)
    seen: dict[str, int] = {}
    result = []
    for index in range(audio.get_device_count()):
        info = audio.get_device_info_by_index(index)
        if info["hostApi"] != api["index"] or info["maxOutputChannels"] < 1 or info.get("isLoopbackDevice"):
            continue
        name = info["name"]
        seen[name] = seen.get(name, 0) + 1
        key = name if seen[name] == 1 else f"{name} #{seen[name]}"
        result.append((key, index, info))
    return result


def _default_index(audio: pa.PyAudio) -> int:
    return audio.get_host_api_info_by_type(pa.paWASAPI)["defaultOutputDevice"]


def snapshot() -> Snapshot:
    """Blocking; call from a worker thread."""
    with _lock:
        try:
            audio = _instance()
            outputs = _output_infos(audio)
            default_index = _default_index(audio)
        except Exception as exc:
            raise AudioError(str(exc) or exc.__class__.__name__) from exc
    devices = tuple(Device(key, info["name"]) for key, _, info in outputs)
    default = next((Device(key, info["name"]) for key, index, info in outputs if index == default_index), None)
    return Snapshot(devices, default)


def delay_blocks(delay_ms: int) -> int:
    clamped = max(0, min(MAX_DELAY_MS, int(delay_ms)))
    return round(clamped / BLOCK_MS)


def _open(**kwargs):
    with _lock:
        return _instance().open(**kwargs)


def _frames(raw: bytes, channels: int) -> np.ndarray:
    """Captured bytes as float32 stereo frames."""
    samples = np.frombuffer(raw, dtype=np.float32).reshape(-1, channels)
    if channels == 1:
        return np.repeat(samples, 2, axis=1)
    return samples[:, :CHANNELS]


def _push(q: queue.Queue, block: np.ndarray, limit: int) -> None:
    q.put(block)
    while q.qsize() > limit:  # never let a copy fall far behind the source
        try:
            q.get_nowait()
        except queue.Empty:
            break


class Resampler:
    """Linear resampling of a stream that comes in blocks. Keeps its position between blocks, so
    the output has no gaps at the block edges."""

    def __init__(self, source_rate: int, target_rate: int) -> None:
        self.step = source_rate / target_rate  # source frames per output frame
        self.pos = 0.0  # position of the next output frame, relative to the start of the next block
        self.last = np.zeros((1, CHANNELS), dtype=np.float32)

    def process(self, block: np.ndarray) -> np.ndarray:
        if self.step == 1.0:
            return block
        end = len(block)
        ext = np.vstack((self.last, block))  # ext[k] is block[k - 1]
        positions = np.arange(self.pos, end - 1, self.step)
        q = positions + 1.0
        i0 = np.floor(q).astype(np.int64)
        frac = (q - i0).astype(np.float32)[:, None]
        out = ext[i0] * (1.0 - frac) + ext[i0 + 1] * frac
        next_pos = positions[-1] + self.step if positions.size else self.pos
        self.pos = next_pos - end
        self.last = block[-1:].copy()
        return out.astype(np.float32)


class Split:
    """One running split. start() and stop() wait for their threads: call them from a worker thread."""

    def __init__(self) -> None:
        self.source_id: str | None = None  # the default output that is captured
        self.error: str | None = None  # why the split stopped by itself, e.g. a device was unplugged
        self._stop: threading.Event | None = None
        self._threads: list[threading.Thread] = []
        self._gains: dict[str, float] = {}

    @property
    def running(self) -> bool:
        stop = self._stop  # read once: a worker thread may stop the split meanwhile
        return stop is not None and not stop.is_set()

    def start(self, source_id: str, delays: dict[str, int], gains: dict[str, float]) -> None:
        """Copy the default output to every output in `delays` (device id -> delay in ms); gains: id -> 0..1."""
        if not delays:
            raise AudioError("Kein Gerät ausgewählt")
        self.stop()
        self.error = None
        with _lock:
            try:
                audio = _instance()
                outputs = {key: (index, info) for key, index, info in _output_infos(audio)}
                default_index = _default_index(audio)
                default_info = audio.get_device_info_by_index(default_index)
                loopback = audio.get_wasapi_loopback_analogue_by_index(default_index)
            except Exception as exc:
                raise AudioError(str(exc) or exc.__class__.__name__) from exc
        default_key = next((key for key, (index, _) in outputs.items() if index == default_index), None)
        if default_key != source_id:
            raise AudioError("Das Standardgerät hat sich geändert")
        source_rate = int(default_info["defaultSampleRate"])
        ports = {}
        for device_id in delays:
            if device_id not in outputs or device_id == default_key:
                raise AudioError("Gerät nicht mehr vorhanden")
            index, info = outputs[device_id]
            ports[device_id] = _Port(device_id, index, int(info["defaultSampleRate"]), min(CHANNELS, int(info["maxOutputChannels"])))
        frames = source_rate * BLOCK_MS // 1000

        stop = threading.Event()
        self.source_id = source_id
        self._stop = stop
        self._gains = dict(gains)
        queues = {key: queue.Queue() for key in ports}
        limits = {key: delay_blocks(delays[key]) + SLACK_BLOCKS for key in ports}
        default_port = _Port(source_id, default_index, source_rate, min(CHANNELS, int(default_info["maxOutputChannels"])))
        self._threads = [
            threading.Thread(target=self._keep_alive, args=(default_port, frames, stop), daemon=True),
            threading.Thread(
                target=self._capture,
                args=(loopback["index"], source_rate, min(CHANNELS, int(loopback["maxInputChannels"])), frames, queues, limits, stop),
                daemon=True,
            ),
        ]
        for key, port in ports.items():
            self._threads.append(
                threading.Thread(
                    target=self._play,
                    args=(port, source_rate, frames, queues[key], delay_blocks(delays[key]), stop),
                    daemon=True,
                )
            )
        for thread in self._threads:
            thread.start()

    def set_gain(self, device_id: str, gain: float) -> None:
        """Volume of one copy; takes effect on the next block."""
        self._gains[device_id] = max(0.0, min(1.0, gain))

    def stop(self) -> None:
        stop, threads = self._stop, self._threads
        if stop is None:
            return
        stop.set()
        for thread in threads:
            thread.join(JOIN_S)
        self._stop, self._threads, self.source_id = None, [], None

    def _fail(self, stop: threading.Event, exc: Exception) -> None:
        self.error = str(exc) or exc.__class__.__name__
        stop.set()

    def _keep_alive(self, port: _Port, frames: int, stop: threading.Event) -> None:
        """Silent playback on the default output, so Windows keeps delivering its loopback audio."""
        try:
            stream = _open(
                format=pa.paFloat32, channels=port.channels, rate=port.rate, output=True,
                output_device_index=port.index, frames_per_buffer=frames,
            )
            silence = np.zeros((frames, port.channels), dtype=np.float32).tobytes()
            try:
                while not stop.is_set():
                    stream.write(silence)
            finally:
                stream.close()
        except Exception as exc:
            self._fail(stop, exc)

    def _capture(self, index, rate, channels, frames, queues, limits, stop) -> None:
        try:
            stream = _open(
                format=pa.paFloat32, channels=channels, rate=rate, input=True,
                input_device_index=index, frames_per_buffer=frames,
            )
            try:
                while not stop.is_set():
                    block = _frames(stream.read(frames, exception_on_overflow=False), channels)
                    for key, q in queues.items():
                        _push(q, block, limits[key])
            finally:
                stream.close()
        except Exception as exc:
            self._fail(stop, exc)

    def _play(self, port: _Port, source_rate, frames, q, wait_blocks, stop) -> None:
        try:
            out_frames = port.rate * BLOCK_MS // 1000
            stream = _open(
                format=pa.paFloat32, channels=port.channels, rate=port.rate, output=True,
                output_device_index=port.index, frames_per_buffer=out_frames,
            )
            try:
                resampler = Resampler(source_rate, port.rate)
                silence = np.zeros((frames, CHANNELS), dtype=np.float32)
                while q.qsize() < wait_blocks and not stop.is_set():  # buffer the delay first
                    time.sleep(POLL_S)
                while not stop.is_set():
                    try:
                        block = q.get(timeout=IDLE_S)
                    except queue.Empty:
                        block = silence
                    out = resampler.process(block) * self._gains.get(port.key, 1.0)
                    if port.channels == 1:
                        out = out.mean(axis=1, keepdims=True)
                    stream.write(np.clip(out, -1.0, 1.0).astype(np.float32).tobytes())
            finally:
                stream.close()
        except Exception as exc:
            self._fail(stop, exc)
