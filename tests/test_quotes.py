"""The round's file is replaced whole and readable; the archive keeps every round, compresses past days, drops old."""

import calendar
import gzip
import json
import os
import stat
import time

from feedfetch import config, quotes


def at(day: str) -> float:
    return calendar.timegm(time.strptime(day, "%Y-%m-%d")) + 3600


def test_the_document_has_every_coin_in_order_and_each_sources_currency():
    results = {"binance": [("BTC", "58507.78", None, 10.0)], "coinbase": [("BTC", "58403.34", 9.5, 10.1)]}
    doc = quotes.document(results, 11.0)
    assert list(doc["coins"]) == list(config.COINS)
    assert doc["version"] == 1 and doc["written"] == 11.0
    assert doc["coins"]["BTC"] == [
        {"source": "binance", "quote": "USDT", "price": "58507.78", "at": None, "received": 10.0},
        {"source": "coinbase", "quote": "USD", "price": "58403.34", "at": 9.5, "received": 10.1},
    ]
    assert doc["coins"]["ETH"] == []


def test_the_file_is_replaced_whole_and_readable_by_others(tmp_path):
    quotes.write(str(tmp_path), quotes.document({}, 1.0))
    quotes.write(str(tmp_path), quotes.document({"gate": [("SUI", "0.63", None, 2.0)]}, 2.0))
    path = tmp_path / quotes.NAME
    assert json.loads(path.read_text())["written"] == 2.0
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o644
    assert sorted(os.listdir(tmp_path)) == [quotes.NAME]


def test_the_archive_adds_a_line_a_round_and_packs_past_days_and_drops_old_ones(tmp_path):
    archive = quotes.Archive(str(tmp_path))
    folder = tmp_path / quotes.ARCHIVE
    (folder / "quotes-2026-11-01.jsonl.gz").write_bytes(gzip.compress(b"old\n"))
    (folder / "quotes-2026-11-19.jsonl").write_text('{"t":1}\n')
    (folder / "notes.txt").write_text("left alone")
    archive.add(quotes.document({"okx": [("BTC", "1.5", 3.0, 4.0)]}, at("2026-11-20")))
    archive.add(quotes.document({}, at("2026-11-20") + 10))
    names = sorted(os.listdir(folder))
    assert names == ["notes.txt", "quotes-2026-11-19.jsonl.gz", "quotes-2026-11-20.jsonl"]
    assert gzip.decompress((folder / "quotes-2026-11-19.jsonl.gz").read_bytes()) == b'{"t":1}\n'
    lines = (folder / "quotes-2026-11-20.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["q"]["BTC"] == [["okx", "1.5", 3.0, 4.0]]


def test_eight_days_are_kept(tmp_path):
    archive = quotes.Archive(str(tmp_path))
    folder = tmp_path / quotes.ARCHIVE
    for d in range(10, 21):
        (folder / f"quotes-2026-11-{d:02d}.jsonl.gz").write_bytes(gzip.compress(b"x\n"))
    archive.add(quotes.document({}, at("2026-11-21")))
    kept = sorted(n[7:17] for n in os.listdir(folder))
    assert kept[0] == "2026-11-14" and kept[-1] == "2026-11-21" and len(kept) == config.KEEP_DAYS
