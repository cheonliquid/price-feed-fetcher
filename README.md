# price-feed-fetcher

Every ten seconds this service reads the public ticker prices of ten coins from six exchanges and writes them, as the
exchanges wrote them, to one JSON file. It holds no keys and talks to no blockchain node. It was written for the
CHEON:LIQUID test network, where a separate service (not in this repository) reads the file and puts prices on chain.

| Source | Request | Pair | Time in the answer |
| --- | --- | --- | --- |
| Binance | one request for all coins | `BTCUSDT` ... | none (time received is used) |
| Coinbase | one request per coin | `BTC-USD` ... | the last trade's |
| Kraken | one request for all coins | `XBTUSD`, `XDGUSD`, `ETHUSD` ... (answers as `XXBTZUSD`, `XDGUSD`, `XETHZUSD`, `XXRPZUSD`, the rest as asked) | none |
| OKX | one request per coin | `BTC-USDT` ... | the ticker's |
| Bybit | one request per coin | `BTCUSDT` ... | the response's |
| Gate | one request per coin | `BTC_USDT` ... | none |

A dollar stablecoin counts as one dollar. Each entry in the file keeps its quote currency (`USD` or `USDT`), so a
consumer can tell them apart. Every pair was checked against the live APIs, and all six sources list all ten coins.

## The file (format version 1)

`quotes.json` in the output folder is replaced whole each round (written next to the target, flushed, then renamed over
it):

```json
{"version": 1, "written": 1795264284.1,
 "coins": {"BTC": [{"source": "binance", "quote": "USDT", "price": "58507.78", "at": null, "received": 1795264283.9},
                   {"source": "coinbase", "quote": "USD", "price": "58403.34", "at": 1795264282.6, "received": 1795264284.0}],
           "ETH": []}}
```

- `coins` lists every coin in a fixed order. A coin no source answered has an empty list.
- `price` is the source's own text, a plain positive decimal (digits, at most one point, at most 32 characters, below
  10^9). Anything else a source sends is left out.
- `at` is the source's own timestamp for the price in seconds, or `null` when it gives none. `received` is when the
  answer arrived. A consumer should age a price by `at`, or by `received` when `at` is null.
- `written` is when the file was made. A consumer that finds it old should ignore it.

Each round is also appended to `archive/quotes-YYYY-MM-DD.jsonl` (UTC day, one line per round:
`{"t": written, "q": {coin: [[source, price, at, received], ...]}}`). Past days are gzipped and files older than eight
days are deleted. The archive lets you replay a consumer's rules against a week of real quotes.

## Running

```sh
pip install -e .
mkdir -p /tmp/quotes
FEEDFETCH_OUT=/tmp/quotes python -m feedfetch
```

`FEEDFETCH_OUT` must name an existing folder, or the process stops at start. Logs are one JSON object per line on
stdout.

Each source gets 4 s per request and 8 s in total per round. A source that fails or answers late contributes nothing
that round. A source that keeps failing is logged once every five minutes with the number of rounds it has failed, and
a round summary is logged every five minutes.

After two rounds in a row in which no source answered, or two rounds in a row with a connection-pool timeout, the
process exits with status 1. Run it under a supervisor (systemd, or a container restart policy) so it comes back with
a fresh HTTP client. This guards against an HTTP client that wedges while the network is fine, which happened once in
operation and lasted close to two hours until a restart.

The `Dockerfile` builds a small image that runs as an unprivileged user and needs nothing from the distribution's
package mirrors. Start the container with an init process (`--init`) and mount the output folder.

## Checks

```sh
pip install -e ".[dev]"
ruff check .
pytest
```

The tests read each source's answer in the shape the live API returned, refuse anything that is not a price, check that
the file is replaced whole, and check that archive days are compressed and removed.
