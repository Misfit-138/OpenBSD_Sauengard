#!/usr/bin/env python3
"""Graphical entry point for Sauengard (Python 3 + pygame-ce).

Run with:
    python3 play_sauengard.py

For the thin terminal/CLI wrapper over the same pure engine, run:
    python3 -m sauengard.cli.terminal_ui
"""

from sauengard.gfx.app import SauengardApp


def main() -> None:
    app = SauengardApp()
    app.run()


if __name__ == "__main__":
    main()
