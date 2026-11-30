"""Starts MatControl without a console window (Start menu entry and autostart).

Same as `python -m matcontrol`; `--minimized` starts it in the tray only, `--window` opens a normal window.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from matcontrol.app import main  # noqa: E402

sys.exit(main())
