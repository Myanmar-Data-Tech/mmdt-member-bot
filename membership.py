"""Group membership check: is this Telegram user in at least one registered group?

Results are cached per (group, user): yes for 5 minutes, no for 30 seconds. Any Telegram
error fails closed (not a member) and is not cached. Only the exception class is logged,
never ids or usernames.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Iterable

log = logging.getLogger("mmdt_bot.membership")

YES_TTL = 300.0
NO_TTL = 30.0
MAX_ENTRIES = 4096
_MEMBER_STATUSES = {"member", "administrator", "creator"}


def counts_as_member(chat_member) -> bool:
    status = getattr(chat_member, "status", None)
    if status in _MEMBER_STATUSES:
        return True
    return status == "restricted" and getattr(chat_member, "is_member", False) is True


class GroupMembership:
    def __init__(self, bot, group_ids: Iterable[int], clock: Callable[[], float] = time.monotonic):
        self._bot = bot
        self._groups = tuple(group_ids)
        self._clock = clock
        self._cache: dict = {}  # (group_id, user_id) -> (is_member, expires_at)

    def is_registered_group(self, chat_id: int) -> bool:
        return chat_id in self._groups

    async def is_member(self, user_id: int) -> bool:
        for group_id in self._groups:
            if await self._in_group(group_id, user_id):
                return True
        return False

    async def _in_group(self, group_id: int, user_id: int) -> bool:
        key = (group_id, user_id)
        now = self._clock()
        hit = self._cache.get(key)
        if hit is not None and hit[1] > now:
            return hit[0]
        try:
            member = counts_as_member(await self._bot.get_chat_member(group_id, user_id))
        except Exception as exc:  # fail closed on anything
            log.error("membership check failed: %s", type(exc).__name__)
            return False
        if len(self._cache) >= MAX_ENTRIES:
            self._cache = {k: v for k, v in self._cache.items() if v[1] > now}
            if len(self._cache) >= MAX_ENTRIES:
                self._cache.clear()
        self._cache[key] = (member, now + (YES_TTL if member else NO_TTL))
        return member
