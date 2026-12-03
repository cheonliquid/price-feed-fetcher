"""Each source's answer, in the shape the live API returned when these tests were written, read into quotes; and what
is refused."""

import pytest

from feedfetch import sources
from feedfetch.sources import SourceError

BINANCE = [{"symbol": "BTCUSDT", "price": "58507.78000000"}, {"symbol": "SUIUSDT", "price": "0.63210000"}]
COINBASE = {
    "ask": "58403.34",
    "bid": "58403.33",
    "volume": "30078.445656",
    "trade_id": 1141551857,
    "price": "58403.34",
    "size": "0.00024952",
    "time": "2026-11-21T12:31:22.629617269Z",
    "rfq_volume": "582.111560",
}
KRAKEN = {
    "error": [],
    "result": {
        "ADAUSD": {"c": ["0.140670", "11.29458300"]},
        "AVAXUSD": {"c": ["6.46800", "18.74780000"]},
        "BNBUSD": {"c": ["532.29000", "0.05657"]},
        "LINKUSD": {"c": ["8.477180", "38.97277080"]},
        "SOLUSD": {"c": ["69.03000", "1.69478916"]},
        "SUIUSD": {"c": ["0.63090000", "305.54400"]},
        "XDGUSD": {"c": ["0.053945400", "1830.65375724"]},
        "XETHZUSD": {"c": ["1656.29000", "0.09614288"]},
        "XXBTZUSD": {"c": ["58399.00000", "0.00328388"]},
        "XXRPZUSD": {"c": ["0.90331000", "10.96189189"]},
    },
}
OKX = {
    "code": "0",
    "data": [{"instType": "SPOT", "instId": "BTC-USDT", "last": "58507.9", "ts": "1795264283572"}],
    "msg": "",
}
BYBIT = {
    "retCode": 0,
    "retMsg": "OK",
    "result": {"category": "spot", "list": [{"symbol": "BTCUSDT", "lastPrice": "58515.6"}]},
    "retExtInfo": {},
    "time": 1795264284547,
}
GATE = [{"currency_pair": "BTC_USDT", "last": "58506.2", "lowest_ask": "58506.3"}]


def test_binance_gives_every_listed_coin_without_a_time():
    assert sources.read_binance(BINANCE) == [("BTC", "58507.78000000", None), ("SUI", "0.63210000", None)]


def test_coinbase_gives_the_price_and_the_last_trades_time_with_nanoseconds():
    [(coin, price, at)] = sources.read_coinbase("BTC", COINBASE)
    assert (coin, price) == ("BTC", "58403.34")
    assert at == pytest.approx(1795264282.629617, abs=1e-5)


def test_kraken_maps_its_own_keys_back_to_the_coins():
    got = dict((c, p) for c, p, _ in sources.read_kraken(KRAKEN))
    assert got == {
        "BTC": "58399.00000",
        "ETH": "1656.29000",
        "SOL": "69.03000",
        "XRP": "0.90331000",
        "BNB": "532.29000",
        "DOGE": "0.053945400",
        "ADA": "0.140670",
        "AVAX": "6.46800",
        "LINK": "8.477180",
        "SUI": "0.63090000",
    }


def test_okx_bybit_and_gate_read_one_coin_with_their_times():
    assert sources.read_okx("BTC", OKX) == [("BTC", "58507.9", 1795264283.572)]
    assert sources.read_bybit("BTC", BYBIT) == [("BTC", "58515.6", 1795264284.547)]
    assert sources.read_gate("BTC", GATE) == [("BTC", "58506.2", None)]


def test_an_answer_for_another_pair_gives_nothing():
    assert sources.read_okx("ETH", OKX) == []
    assert sources.read_bybit("ETH", BYBIT) == []
    assert sources.read_gate("ETH", GATE) == []


@pytest.mark.parametrize(
    "value",
    ["0", "0.0", "-1", "1e5", "NaN", "Infinity", " 1", "1,000", "1.", ".5", "1000000000", "9" * 40]
    + [58000.1, None, True],
)
def test_anything_but_a_plain_positive_decimal_below_the_ceiling_is_not_a_price(value):
    assert sources.price(value) is None


def test_a_bad_price_from_one_source_row_leaves_the_others():
    rows = [{"symbol": "BTCUSDT", "price": "NaN"}, {"symbol": "ETHUSDT", "price": "1656.1"}, "junk", {"symbol": 3}]
    assert sources.read_binance(rows) == [("ETH", "1656.1", None)]


def test_an_error_answer_raises_a_source_error():
    with pytest.raises(SourceError):
        sources.read_kraken({"error": ["EGeneral:Too many requests"], "result": {}})
    with pytest.raises(SourceError):
        sources.read_okx("BTC", {"code": "50011", "data": [], "msg": "Too Many Requests"})
    with pytest.raises(SourceError):
        sources.read_bybit("BTC", {"retCode": 10006, "retMsg": "Too many visits!"})
    with pytest.raises(SourceError):
        sources.read_binance({"code": -1121, "msg": "Invalid symbol."})


def test_times_that_are_not_well_formed_are_none():
    assert sources.iso_time("2026-11-21 12:31:22") is None
    assert sources.iso_time("2026-11-21T12:31:22+00:00") is None
    assert sources.millis("12a") is None
    assert sources.millis(True) is None
    assert sources.iso_time("2026-11-21T12:31:22Z") == 1795264282.0
