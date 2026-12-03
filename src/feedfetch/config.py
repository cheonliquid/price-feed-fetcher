"""All settings of the price fetcher.

The output folder comes from the environment, and a missing or invalid value stops the start. The coins, the sources,
each source's pair names, the timings and the archive length are constants in this module.
"""

from __future__ import annotations

import os

# One round every ten seconds, timed from its start. A source gets REQUEST_SECONDS per request and SOURCE_SECONDS in
# total per round, so a slow source never holds back the round's file.
EVERY_SECONDS = 10
REQUEST_SECONDS = 4.0
SOURCE_SECONDS = 8.0
# The ten coins, in the order the file lists them.
COINS = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "SUI")
# A price the file accepts: a plain positive decimal, at most PRICE_CHARS characters and below PRICE_CEILING dollars.
PRICE_CHARS = 32
PRICE_CEILING = 10**9
# Days of archive files kept for replaying a consumer's rules (a week of ten-second quotes). Past days are compressed
# and older ones are removed.
KEEP_DAYS = 8
# A source that keeps failing is logged once per this many seconds, with its count of failed rounds.
FAILURE_LOG_SECONDS = 300
# A round summary goes to the log once per this many seconds.
SUMMARY_SECONDS = 300
# Rounds in a row with no source answering after which the process exits, so its supervisor restarts it with a new
# client. In operation, every request of a long-running process once failed (PoolTimeout or out of time) for close to
# two hours while the network was fine, and no coin had a price in that time. A restart ended it at once.
STALL_ROUNDS = 2
# A working client never hits a connection-pool timeout here (at most six requests at once, twelve slots). One means
# a slot leaked, for example a request cut off by its source's deadline, and the pool is going bad. POOL_ROUNDS rounds
# in a row with one also end the process, before coins run short of fresh sources. The stall above began this way,
# with only some sources failing.
POOL_ROUNDS = 2
USER_AGENT = "feedfetch/0.1"

# The six public sources. Each answers over HTTPS with the server name checked, and none needs a key.
BINANCE = "https://api.binance.com/api/v3/ticker/price"
COINBASE = "https://api.exchange.coinbase.com/products/{pair}/ticker"
KRAKEN = "https://api.kraken.com/0/public/Ticker"
OKX = "https://www.okx.com/api/v5/market/ticker"
BYBIT = "https://api.bybit.com/v5/market/tickers"
GATE = "https://api.gateio.ws/api/v4/spot/tickers"

# Each source's pair for each coin and the currency it quotes in. A dollar stablecoin counts as one dollar, and each
# entry in the file keeps its quote currency so a consumer can tell them apart.
SOURCES = ("binance", "coinbase", "kraken", "okx", "bybit", "gate")
QUOTE = {"binance": "USDT", "coinbase": "USD", "kraken": "USD", "okx": "USDT", "bybit": "USDT", "gate": "USDT"}
BINANCE_PAIRS = {coin: f"{coin}USDT" for coin in COINS}
COINBASE_PAIRS = {coin: f"{coin}-USD" for coin in COINS}
# Kraken takes its short names in the request and answers under its own keys (checked against the live API).
KRAKEN_ASK = {coin: f"{coin}USD" for coin in COINS} | {"BTC": "XBTUSD", "DOGE": "XDGUSD"}
KRAKEN_KEYS = {coin: f"{coin}USD" for coin in COINS} | {
    "BTC": "XXBTZUSD",
    "ETH": "XETHZUSD",
    "XRP": "XXRPZUSD",
    "DOGE": "XDGUSD",
}
OKX_PAIRS = {coin: f"{coin}-USDT" for coin in COINS}
BYBIT_PAIRS = {coin: f"{coin}USDT" for coin in COINS}
GATE_PAIRS = {coin: f"{coin}_USDT" for coin in COINS}


class ConfigError(RuntimeError):
    """A setting is missing or wrong."""


def out_dir() -> str:
    """The output folder, which holds quotes.json and archive/. It must already exist."""
    value = os.environ.get("FEEDFETCH_OUT", "").strip()
    if not value:
        raise ConfigError("FEEDFETCH_OUT must be set")
    if not os.path.isdir(value):
        raise ConfigError("FEEDFETCH_OUT must be an existing folder")
    return value
