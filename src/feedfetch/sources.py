"""The six sources: what to ask each one and how to read its answer into quotes.

An answer reads into (coin, price, at): the price exactly as the source wrote it (checked here to be a plain positive
decimal) and the source's own time for it, or None when it gives none. Asking adds the time the answer was received,
which a consumer uses when the source gives no time. A coin the source leaves out, or answers with something that is
not a price, is skipped.
"""

from __future__ import annotations

import calendar
import json
import re
import time
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from feedfetch import config

Read = tuple[str, str, float | None]
Quote = tuple[str, str, float | None, float]
PLAIN = re.compile(r"[0-9]+(\.[0-9]+)?")
ISO = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z")


class SourceError(RuntimeError):
    """The source did not answer as expected (its message names the kind, never a body)."""


def price(value: Any) -> str | None:
    """The value when it is a plain positive decimal below the ceiling (as a string), else None."""
    if not isinstance(value, str) or len(value) > config.PRICE_CHARS or not PLAIN.fullmatch(value):
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    if not 0 < number < config.PRICE_CEILING:
        return None
    return value


def iso_time(value: Any) -> float | None:
    """Seconds since 1970 of an ISO time in UTC ending in Z (any number of fraction digits), else None."""
    if not isinstance(value, str):
        return None
    found = ISO.fullmatch(value)
    if not found:
        return None
    whole = calendar.timegm(time.strptime(found.group(1), "%Y-%m-%dT%H:%M:%S"))
    return whole + (float("0" + found.group(2)) if found.group(2) else 0.0)


def millis(value: Any) -> float | None:
    """Seconds of a time in milliseconds (a number or a string of digits), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value / 1000
    if isinstance(value, str) and value.isdigit() and len(value) <= 16:
        return int(value) / 1000
    return None


# ---------------------------------------------------------------- reading answers (pure, tested)


def read_binance(body: Any) -> list[Read]:
    if not isinstance(body, list):
        raise SourceError("binance: not a list")
    by_pair = {pair: coin for coin, pair in config.BINANCE_PAIRS.items()}
    out: list[Read] = []
    for row in body:
        if not isinstance(row, dict):
            continue
        coin = by_pair.get(row.get("symbol"))
        p = price(row.get("price"))
        if coin and p:
            out.append((coin, p, None))
    return out


def read_coinbase(coin: str, body: Any) -> list[Read]:
    if not isinstance(body, dict):
        raise SourceError("coinbase: not an object")
    p = price(body.get("price"))
    return [(coin, p, iso_time(body.get("time")))] if p else []


def read_kraken(body: Any) -> list[Read]:
    if not isinstance(body, dict) or body.get("error") or not isinstance(body.get("result"), dict):
        raise SourceError("kraken: an error or no result")
    result = body["result"]
    out: list[Read] = []
    for coin, key in config.KRAKEN_KEYS.items():
        row = result.get(key)
        last = row.get("c") if isinstance(row, dict) else None
        p = price(last[0]) if isinstance(last, list) and last else None
        if p:
            out.append((coin, p, None))
    return out


def read_okx(coin: str, body: Any) -> list[Read]:
    if not isinstance(body, dict) or body.get("code") != "0" or not isinstance(body.get("data"), list):
        raise SourceError("okx: an error or no data")
    for row in body["data"]:
        if isinstance(row, dict) and row.get("instId") == config.OKX_PAIRS[coin]:
            p = price(row.get("last"))
            return [(coin, p, millis(row.get("ts")))] if p else []
    return []


def read_bybit(coin: str, body: Any) -> list[Read]:
    if not isinstance(body, dict) or body.get("retCode") != 0 or not isinstance(body.get("result"), dict):
        raise SourceError("bybit: an error or no result")
    rows = body["result"].get("list")
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("symbol") == config.BYBIT_PAIRS[coin]:
            p = price(row.get("lastPrice"))
            return [(coin, p, millis(body.get("time")))] if p else []
    return []


def read_gate(coin: str, body: Any) -> list[Read]:
    if not isinstance(body, list):
        raise SourceError("gate: not a list")
    for row in body:
        if isinstance(row, dict) and row.get("currency_pair") == config.GATE_PAIRS[coin]:
            p = price(row.get("last"))
            return [(coin, p, None)] if p else []
    return []


# ---------------------------------------------------------------- asking


async def _get(client: httpx.AsyncClient, url: str, params: dict[str, str] | None = None) -> tuple[Any, float]:
    """The answer's JSON and the time it was received."""
    try:
        reply = await client.get(url, params=params)
    except httpx.HTTPError as error:
        raise SourceError(f"no answer: {type(error).__name__}") from None
    received = time.time()
    if reply.status_code != 200:
        raise SourceError(f"status {reply.status_code}")
    try:
        return reply.json(), received
    except ValueError:
        raise SourceError("not JSON") from None


def _stamped(reads: list[Read], received: float) -> list[Quote]:
    return [(coin, p, at, received) for coin, p, at in reads]


async def binance(client: httpx.AsyncClient) -> list[Quote]:
    symbols = json.dumps([config.BINANCE_PAIRS[c] for c in config.COINS], separators=(",", ":"))
    body, received = await _get(client, config.BINANCE, {"symbols": symbols})
    return _stamped(read_binance(body), received)


async def kraken(client: httpx.AsyncClient) -> list[Quote]:
    body, received = await _get(client, config.KRAKEN, {"pair": ",".join(config.KRAKEN_ASK[c] for c in config.COINS)})
    return _stamped(read_kraken(body), received)


Asker = Callable[[httpx.AsyncClient, str], Awaitable[list[Quote]]]


async def _each(client: httpx.AsyncClient, ask: Asker) -> list[Quote]:
    """A source asked coin by coin, one request at a time: a coin that fails leaves the others; all failing raises."""
    out: list[Quote] = []
    failed: SourceError | None = None
    for coin in config.COINS:
        try:
            out.extend(await ask(client, coin))
        except SourceError as error:
            failed = error
    if failed and not out:
        raise failed
    return out


async def _coinbase(client: httpx.AsyncClient, coin: str) -> list[Quote]:
    body, received = await _get(client, config.COINBASE.format(pair=config.COINBASE_PAIRS[coin]))
    return _stamped(read_coinbase(coin, body), received)


async def _okx(client: httpx.AsyncClient, coin: str) -> list[Quote]:
    body, received = await _get(client, config.OKX, {"instId": config.OKX_PAIRS[coin]})
    return _stamped(read_okx(coin, body), received)


async def _bybit(client: httpx.AsyncClient, coin: str) -> list[Quote]:
    body, received = await _get(client, config.BYBIT, {"category": "spot", "symbol": config.BYBIT_PAIRS[coin]})
    return _stamped(read_bybit(coin, body), received)


async def _gate(client: httpx.AsyncClient, coin: str) -> list[Quote]:
    body, received = await _get(client, config.GATE, {"currency_pair": config.GATE_PAIRS[coin]})
    return _stamped(read_gate(coin, body), received)


async def coinbase(client: httpx.AsyncClient) -> list[Quote]:
    return await _each(client, _coinbase)


async def okx(client: httpx.AsyncClient) -> list[Quote]:
    return await _each(client, _okx)


async def bybit(client: httpx.AsyncClient) -> list[Quote]:
    return await _each(client, _bybit)


async def gate(client: httpx.AsyncClient) -> list[Quote]:
    return await _each(client, _gate)


ASK: dict[str, Callable[[httpx.AsyncClient], Awaitable[list[Quote]]]] = {
    "binance": binance,
    "coinbase": coinbase,
    "kraken": kraken,
    "okx": okx,
    "bybit": bybit,
    "gate": gate,
}
