"""Logs.

- Command log: one JSON line per command in %LOCALAPPDATA%\\Bindu\\logs\\YYYY-MM-DD.jsonl
  (heard, route, plan, results, timing_ms, status). Files older than
  `privacy.log_days` are deleted.
- App log: bindu.log in the same folder, for start-up problems and crashes.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

STATUSES = {"done", "failed", "cancelled", "rejected", "not_understood"}


class CommandLog:
    def __init__(self, folder: Path, keep_days: int = 7):
        self.folder = Path(folder)
        self.keep_days = keep_days
        self.folder.mkdir(parents=True, exist_ok=True)

    def write(self, record: dict[str, Any]) -> Path:
        record = {"id": datetime.now().isoformat(timespec="milliseconds"), **record}
        path = self.folder / f"{datetime.now():%Y-%m-%d}.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        return path

    def cleanup(self) -> int:
        cutoff = datetime.now() - timedelta(days=self.keep_days)
        removed = 0
        for f in self.folder.glob("*.jsonl"):
            try:
                day = datetime.strptime(f.stem, "%Y-%m-%d")
            except ValueError:
                continue
            if day < cutoff.replace(hour=0, minute=0, second=0, microsecond=0):
                f.unlink(missing_ok=True)
                removed += 1
        return removed


def setup_logging(folder: Path, console: bool = False, level: int = logging.INFO) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(folder / "bindu.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if console:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    logging.Formatter.converter = time.localtime
