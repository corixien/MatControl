"""CPU, RAM and network numbers for the System tile (psutil). A small sampler keeps the previous
network counters so each sample() reports the rate since the last call."""

import time
from collections.abc import Callable
from dataclasses import dataclass

import psutil

GB = 1024**3
IGNORED_NICS = ("loopback", "pseudo", "vethernet", "teredo", "isatap")  # virtual adapters, not real traffic


@dataclass(frozen=True)
class Stats:
    cpu_percent: float
    ram_used_gb: float
    ram_total_gb: float
    ram_percent: float
    rx_bytes_per_s: float
    tx_bytes_per_s: float


def read_totals() -> tuple[int, int]:
    """Total (received, sent) bytes over all real network adapters."""
    rx = tx = 0
    for name, counters in psutil.net_io_counters(pernic=True).items():
        if any(token in name.lower() for token in IGNORED_NICS):
            continue
        rx += counters.bytes_recv
        tx += counters.bytes_sent
    return rx, tx


def format_rate(bytes_per_s: float) -> str:
    value = max(0.0, bytes_per_s)
    for unit in ("B/s", "KB/s", "MB/s"):
        if value < 1000:
            return f"{value:.0f} {unit}" if unit == "B/s" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} GB/s"


class Sampler:
    def __init__(
        self,
        read_net: Callable[[], tuple[int, int]] = read_totals,
        cpu: Callable[[], float] = lambda: psutil.cpu_percent(interval=None),
        memory: Callable[[], object] = psutil.virtual_memory,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._read_net = read_net
        self._cpu = cpu
        self._memory = memory
        self._clock = clock
        self.reset()

    def reset(self) -> None:
        """Take a new baseline; the next sample() reports CPU and network since now."""
        self._cpu()  # psutil reports CPU since its previous call: this call starts the interval
        self._rx, self._tx = self._read_net()
        self._at = self._clock()

    def sample(self) -> Stats:
        rx, tx = self._read_net()
        now = self._clock()
        elapsed = max(now - self._at, 1e-3)
        memory = self._memory()
        stats = Stats(
            cpu_percent=float(self._cpu()),
            ram_used_gb=memory.used / GB,
            ram_total_gb=memory.total / GB,
            ram_percent=float(memory.percent),
            rx_bytes_per_s=max(0, rx - self._rx) / elapsed,
            tx_bytes_per_s=max(0, tx - self._tx) / elapsed,
        )
        self._rx, self._tx, self._at = rx, tx, now
        return stats
