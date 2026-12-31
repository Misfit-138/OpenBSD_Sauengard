"""Graphical entry point for Sauengard (Python 3 + pygame-ce).

Run with:
    python3 play_sauengard.py

For the thin terminal/CLI wrapper over the same pure engine, run:
    python3 -m sauengard.cli.terminal_ui
"""

import sys

from sauengard.gfx.app import SauengardApp


def main() -> None:
    windowed = any(arg in ("--windowed", "-w") for arg in sys.argv[1:])
    app = SauengardApp(fullscreen=(False if windowed else None))
    app.run()


if __name__ == "__main__":
    main()
