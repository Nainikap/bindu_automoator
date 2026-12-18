import json
import os
import time
from datetime import datetime, timedelta

from bindu.log import CommandLog


def test_write_and_cleanup(tmp_path):
    log = CommandLog(tmp_path, keep_days=7)
    path = log.write({"heard": "next page", "status": "done"})
    line = json.loads(path.read_text(encoding="utf-8").strip())
    assert line["heard"] == "next page" and "id" in line

    old = tmp_path / f"{datetime.now() - timedelta(days=9):%Y-%m-%d}.jsonl"
    old.write_text("{}\n")
    keep = tmp_path / f"{datetime.now() - timedelta(days=3):%Y-%m-%d}.jsonl"
    keep.write_text("{}\n")
    assert log.cleanup() == 1
    assert not old.exists() and keep.exists() and path.exists()
