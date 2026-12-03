"""One round: ask every source at once (each within its time limit), replace the file, archive the round.

A source that fails or runs out of time gives no quotes that round. The file holds only what was answered, and the
consumer decides from it. Failures are logged by kind, at most once per FAILURE_LOG_SECONDS for each source.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Any

import httpx

from feedfetch import config, quotes, sources


def say(event: str, **fields: Any) -> None:
    print(json.dumps({"time": int(time.time()), "event": event, **fields}), file=sys.stdout, flush=True)


def client() -> httpx.AsyncClient:
    """HTTPS with the server name checked, IPv4 only (the host it was written for allows only outbound IPv4 on
    port 443), no redirects followed, and a few connections kept open between rounds."""
    return httpx.AsyncClient(
        timeout=config.REQUEST_SECONDS,
        # the source address of outgoing connections (IPv4), not a listening one
        transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=0),  # noqa: S104
        headers={"user-agent": config.USER_AGENT, "accept": "application/json"},
        follow_redirects=False,
        limits=httpx.Limits(max_connections=12, max_keepalive_connections=12),
    )


class Fetcher:
    def __init__(self, http: httpx.AsyncClient, out: str) -> None:
        self.http = http
        self.out = out
        self.archive = quotes.Archive(out)
        self.failing: dict[str, int] = {}
        self.logged: dict[str, float] = {}
        self.summarised = 0.0
        self.rounds = 0
        self.empty_rounds = 0  # rounds in a row in which no source answered (checked in __main__)
        self.pool_rounds = 0  # rounds in a row with a connection-pool timeout (a leaking pool)
        self._pool_now = False

    async def _one(self, source: str) -> list[sources.Quote]:
        return await asyncio.wait_for(sources.ASK[source](self.http), config.SOURCE_SECONDS)

    async def round(self) -> dict[str, Any]:
        self._pool_now = False
        answers = await asyncio.gather(*(self._one(s) for s in config.SOURCES), return_exceptions=True)
        results: dict[str, list[sources.Quote]] = {}
        for source, answer in zip(config.SOURCES, answers, strict=True):
            if isinstance(answer, BaseException):
                if not isinstance(answer, Exception):
                    raise answer  # a cancel or an exit, not the source's answer
                self._failed(source, answer)
            else:
                results[source] = answer
                if self.failing.pop(source, 0):
                    say("source back", source=source)
        self.empty_rounds = 0 if results else self.empty_rounds + 1
        self.pool_rounds = self.pool_rounds + 1 if self._pool_now else 0
        doc = quotes.document(results, time.time())
        quotes.write(self.out, doc)
        self.archive.add(doc)
        self.rounds += 1
        self._summary(doc)
        return doc

    def _failed(self, source: str, error: BaseException) -> None:
        self.failing[source] = self.failing.get(source, 0) + 1
        if "PoolTimeout" in str(error):
            self._pool_now = True
        now = time.time()
        if now - self.logged.get(source, 0.0) >= config.FAILURE_LOG_SECONDS:
            self.logged[source] = now
            if isinstance(error, TimeoutError):
                kind = "out of time"
            elif isinstance(error, sources.SourceError):
                kind = str(error)[:120]
            else:  # an error the readers don't expect: log its type only, so no response body reaches the log
                kind = f"unexpected {type(error).__name__}"
            say("source failed", source=source, error=kind, rounds=self.failing[source])

    def _summary(self, doc: dict[str, Any]) -> None:
        now = time.time()
        if now - self.summarised < config.SUMMARY_SECONDS:
            return
        self.summarised = now
        say("rounds", rounds=self.rounds, sources={c: len(rows) for c, rows in doc["coins"].items()})
