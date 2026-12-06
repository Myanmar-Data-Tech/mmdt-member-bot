#!/usr/bin/env python3
"""Offline demo with FAKE data: no network, no Google, no Telegram.

  python scripts/demo_lookup.py alice_fake     # -> expiry date
  python scripts/demo_lookup.py nobody         # -> not registered
  python scripts/demo_lookup.py dupe_fake      # -> admin contact (duplicate rows)
"""
import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from handlers import TRY_LATER, reply_for  # noqa: E402
from sheets import MemberDirectory, SheetsClient, SourceUnavailable  # noqa: E402
from tests.fakes import GID, FakeSheetsSession  # noqa: E402


async def main(username: str) -> None:
    directory = MemberDirectory(SheetsClient(FakeSheetsSession(), "FAKE", GID))
    try:
        print(reply_for(await directory.lookup(username)))
    except SourceUnavailable:
        print(TRY_LATER)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else ""))
