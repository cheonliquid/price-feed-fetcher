"""The round's file and the archive.

quotes.json (format version 1, described in the README) is replaced whole each round: written next to the target,
flushed to disk, then renamed over it, so a reader sees either the old file or the new one and never part of one. Each
round is also appended as one line to that day's archive file (UTC). Past days are compressed, and days older than
KEEP_DAYS are removed.
"""

from __future__ import annotations

import calendar
import gzip
import json
import os
import re
import shutil
import time
from typing import Any

from feedfetch import config
from feedfetch.sources import Quote

VERSION = 1
NAME = "quotes.json"
ARCHIVE = "archive"
DAY_FILE = re.compile(r"quotes-(\d{4}-\d\d-\d\d)\.jsonl(\.gz)?")


def document(results: dict[str, list[Quote]], written: float) -> dict[str, Any]:
    """The file's content: for each coin, every source's price, the source's own time (or null) and the time it was
    received."""
    coins: dict[str, list[dict[str, Any]]] = {coin: [] for coin in config.COINS}
    for source in config.SOURCES:
        for coin, p, at, received in results.get(source, []):
            coins[coin].append(
                {"source": source, "quote": config.QUOTE[source], "price": p, "at": at, "received": received}
            )
    return {"version": VERSION, "written": written, "coins": coins}


def write(out: str, doc: dict[str, Any]) -> None:
    """Replace quotes.json whole, readable by other users (the consumer may run as another account)."""
    path = os.path.join(out, NAME)
    tmp = os.path.join(out, "." + NAME + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def day(seconds: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


class Archive:
    def __init__(self, out: str) -> None:
        self.folder = os.path.join(out, ARCHIVE)
        os.makedirs(self.folder, mode=0o755, exist_ok=True)
        self.today = ""

    def add(self, doc: dict[str, Any]) -> None:
        """One line for the round: {"t": written, "q": {coin: [[source, price, at, received], ...]}}."""
        today = day(doc["written"])
        if today != self.today:
            self.today = today
            self.tidy(today)
        q = {c: [[r["source"], r["price"], r["at"], r["received"]] for r in rows] for c, rows in doc["coins"].items()}
        line = {"t": doc["written"], "q": q}
        with open(os.path.join(self.folder, f"quotes-{today}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")

    def tidy(self, today: str) -> None:
        """Compress the days before today; remove the days older than KEEP_DAYS."""
        oldest = day(calendar.timegm(time.strptime(today, "%Y-%m-%d")) - (config.KEEP_DAYS - 1) * 86_400)
        for name in sorted(os.listdir(self.folder)):
            found = DAY_FILE.fullmatch(name)
            if not found:
                continue
            path = os.path.join(self.folder, name)
            if found.group(1) < oldest:
                os.remove(path)
            elif found.group(1) < today and not found.group(2):
                packed = path + ".gz"
                tmp = packed + ".tmp"
                with open(path, "rb") as src, gzip.open(tmp, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(tmp, packed)
                os.remove(path)
