"""Network state and adapter restart for the Network plugin (Windows).

The state is read without admin rights (psutil). Restarting the adapters needs admin rights: they
are restarted in an elevated PowerShell, so Windows shows its UAC dialog.
"""

import base64
import socket
import subprocess

import psutil

CANCELLED = 1223  # Windows ERROR_CANCELLED: the UAC dialog was dismissed
TIMEOUT_S = 600  # the user may take a while to answer the UAC dialog
STATE_TEXT = {
    "connected": "Verbunden",
    "disconnected": "Getrennt",
}
# Restarts every adapter that is up (Wi-Fi, LAN, LTE stick), e.g. after plugging in a stick.
RESTART_SCRIPT = "Get-NetAdapter | Where-Object Status -eq 'Up' | Restart-NetAdapter -Confirm:$false"
# Start-Process with -Verb RunAs raises when the UAC dialog is dismissed (NativeErrorCode 1223).
ELEVATE_TEMPLATE = (
    "try {{ $p = Start-Process -FilePath powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
    "-ArgumentList '-NoProfile', '-EncodedCommand', '{encoded}'; exit $p.ExitCode }} "
    "catch {{ $e = $_.Exception; while ($e) {{ if ($e.NativeErrorCode -eq {cancelled}) {{ exit {cancelled} }}; "
    "$e = $e.InnerException }}; exit 1 }}"
)


def describe_state(raw: str) -> str:
    """German label for a state from current_state(); unknown values are shown as they are."""
    state = raw.strip().lower()
    return STATE_TEXT.get(state, state.capitalize() if state else "Unbekannt")


def current_state() -> str:
    """"connected" when an adapter is up with an IPv4 address, else "disconnected"."""
    addresses = psutil.net_if_addrs()
    for name, stats in psutil.net_if_stats().items():
        if not stats.isup:
            continue
        for address in addresses.get(name, []):
            ip = address.address
            if address.family == socket.AF_INET and not ip.startswith(("127.", "169.254.")):
                return "connected"
    return "disconnected"


def elevated_command(script: str = RESTART_SCRIPT) -> str:
    """PowerShell command line that runs `script` elevated and exits with its exit code
    (CANCELLED when the user dismissed the UAC dialog)."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")  # no quoting problems
    return ELEVATE_TEMPLATE.format(encoded=encoded, cancelled=CANCELLED)


def restart_adapters() -> int:
    """Blocking; call from a worker thread. Returns the exit code (0 = done, CANCELLED = no admin rights)."""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", elevated_command()],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.returncode
