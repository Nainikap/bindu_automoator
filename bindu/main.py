"""Starts all parts, the event queue and the tray.

Until voice input exists (Phase 4), Bindu runs as a console: type a plan as
JSON (Phase 1) or a sentence (Phases 2-3) and watch it run.
"""

from __future__ import annotations

import argparse

from bindu import __version__
from bindu.config import load_config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bindu", description="Offline voice assistant for Windows.")
    parser.add_argument("--version", action="version", version=f"Bindu {__version__}")
    parser.add_argument("--console", action="store_true", help="typed input instead of the microphone")
    parser.add_argument("--dry-run", action="store_true", help="log actions instead of doing them")
    args = parser.parse_args(argv)

    config = load_config()
    print(f"Bindu {__version__} - LLM {config.llm.model} at {config.llm.host}")
    print("Nothing is wired up yet: start with Phase 1 in docs/build-plan.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
