"""A round against a transport that answers like the sources: every source asked, one failing source leaves the
others, a slow source runs out of its time, and the file and archive are written; the output folder must exist."""

import asyncio
import json

import httpx
import pytest

from feedfetch import config, fetch
from tests.test_sources import BINANCE, COINBASE, GATE, KRAKEN, OKX


def answer(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "api.binance.com":
        assert json.loads(request.url.params["symbols"])[0] == "BTCUSDT"
        return httpx.Response(200, json=BINANCE)
    if host == "api.exchange.coinbase.com":
        return httpx.Response(200, json=COINBASE) if "/BTC-USD/" in request.url.path else httpx.Response(404, json={})
    if host == "api.kraken.com":
        assert request.url.params["pair"].startswith("XBTUSD,ETHUSD")
        return httpx.Response(200, json=KRAKEN)
    if host == "www.okx.com":
        empty = {"code": "0", "data": []}
        return httpx.Response(200, json=OKX if request.url.params["instId"] == "BTC-USDT" else empty)
    if host == "api.bybit.com":
        return httpx.Response(429, text="slow down")
    if host == "api.gateio.ws":
        return httpx.Response(200, json=GATE if request.url.params["currency_pair"] == "BTC_USDT" else [])
    raise AssertionError(host)


async def test_a_round_writes_what_answered_and_logs_what_failed(tmp_path, capsys):
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        doc = await fetch.Fetcher(http, str(tmp_path)).round()
    by_source = {row["source"]: row["price"] for row in doc["coins"]["BTC"]}
    assert by_source == {
        "binance": "58507.78000000",
        "coinbase": "58403.34",
        "kraken": "58399.00000",
        "okx": "58507.9",
        "gate": "58506.2",
    }
    assert [r["source"] for r in doc["coins"]["SUI"]] == ["binance", "kraken"]
    assert json.loads((tmp_path / "quotes.json").read_text()) == doc
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    failed = next(e for e in logged if e["event"] == "source failed")
    assert (failed["source"], failed["error"], failed["rounds"]) == ("bybit", "status 429", 1)


async def test_a_source_that_runs_out_of_time_gives_nothing_and_the_round_goes_on(tmp_path, monkeypatch):
    async def slow(client):
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(config, "SOURCE_SECONDS", 0.05)
    monkeypatch.setitem(fetch.sources.ASK, "kraken", slow)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        doc = await fetch.Fetcher(http, str(tmp_path)).round()
    assert "kraken" not in {row["source"] for row in doc["coins"]["BTC"]}
    assert "binance" in {row["source"] for row in doc["coins"]["BTC"]}


def test_the_output_folder_must_exist(monkeypatch, tmp_path):
    monkeypatch.delenv("FEEDFETCH_OUT", raising=False)
    with pytest.raises(config.ConfigError):
        config.out_dir()
    monkeypatch.setenv("FEEDFETCH_OUT", str(tmp_path / "missing"))
    with pytest.raises(config.ConfigError):
        config.out_dir()
    monkeypatch.setenv("FEEDFETCH_OUT", str(tmp_path))
    assert config.out_dir() == str(tmp_path)


async def test_rounds_with_no_source_or_a_leaking_pool_end_the_process(tmp_path, capsys):
    # A wedged client ends the process so the supervisor starts a new one: either every source fails, or a few fail on
    # the connection pool while the others still answer.
    from feedfetch import __main__ as entry

    def down(request):
        return httpx.Response(503, text="down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as http:
        fetcher = fetch.Fetcher(http, str(tmp_path))
        for _ in range(config.STALL_ROUNDS - 1):
            await fetcher.round()
            assert not entry.stalled(fetcher)
        await fetcher.round()
        assert entry.stalled(fetcher) and fetcher.empty_rounds == config.STALL_ROUNDS
    assert any(json.loads(line)["event"] == "stalled" for line in capsys.readouterr().out.splitlines())

    def pool_out(request):
        if request.url.host in ("api.binance.com", "api.kraken.com"):
            raise httpx.PoolTimeout("no slot", request=request)
        return answer(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(pool_out)) as http:
        fetcher = fetch.Fetcher(http, str(tmp_path))
        for _ in range(config.POOL_ROUNDS - 1):
            doc = await fetcher.round()
            assert doc["coins"]["BTC"] and not entry.stalled(fetcher)  # the others answer
        await fetcher.round()
        assert fetcher.empty_rounds == 0 and fetcher.pool_rounds == config.POOL_ROUNDS and entry.stalled(fetcher)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        fetcher.http = http
        await fetcher.round()  # a round with no pool timeout resets it
    assert fetcher.pool_rounds == 0 and not entry.stalled(fetcher)
