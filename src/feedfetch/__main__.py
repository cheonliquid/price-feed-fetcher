import asyncio
import os
import sys

from feedfetch import config
from feedfetch.fetch import Fetcher, client, say


def stalled(fetcher: Fetcher) -> bool:
    """True after STALL_ROUNDS rounds in a row with no source answering, or POOL_ROUNDS rounds in a row with a
    connection-pool timeout. The process then exits with status 1 and its supervisor starts it again with a new
    client."""
    if fetcher.empty_rounds < config.STALL_ROUNDS and fetcher.pool_rounds < config.POOL_ROUNDS:
        return False
    say("stalled", rounds=fetcher.empty_rounds, poolRounds=fetcher.pool_rounds)
    return True


async def main() -> None:
    out = config.out_dir()
    async with client() as http:
        fetcher = Fetcher(http, out)
        say("start", sources=list(config.SOURCES), coins=list(config.COINS))
        loop = asyncio.get_running_loop()
        while True:
            began = loop.time()
            try:
                await fetcher.round()
            except OSError as error:  # the output folder failed; the consumer will see the file age
                say("not written", error=type(error).__name__, detail=str(error)[:160])
            if stalled(fetcher):
                # exit at once, since closing a stuck client can hang too; the file on disk is always whole
                sys.stdout.flush()
                os._exit(1)
            # One round every ten seconds, timed from its start, so a slow round does not push the next one back.
            await asyncio.sleep(max(1.0, config.EVERY_SECONDS - (loop.time() - began)))


if __name__ == "__main__":
    asyncio.run(main())
