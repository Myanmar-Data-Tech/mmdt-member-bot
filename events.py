"""Upcoming MMDT events, read from the EventHub RSS feed (EVENTS_FEED_URL).

The format is shown in docs/events-feed-example.xml. The feed is public and nothing about members
is sent or kept. If it cannot be read, EventsUnavailable is raised instead of guessing.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional
from urllib.parse import urljoin
from xml.etree import ElementTree

import requests

log = logging.getLogger("mmdt_bot.events")

MYANMAR_TIME = timezone(timedelta(hours=6, minutes=30))
MAX_EVENTS = 6  # events shown, to keep the reply short
MAX_ROLES = 3  # roles shown per event
MAX_FEED_BYTES = 1_000_000
MAX_LINK = 500
_NS = "{https://mmdt-events.istarvz.com/ns/events}"  # the feed's own fields, beyond plain RSS
_HIDDEN = {"ended", "cancelled"}
_POINTS = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?")
_PLACES = re.compile(r"[0-9]{1,4}")
_TIMES = re.compile(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})")


class EventsUnavailable(Exception):
    """The events could not be read. The message never contains a URL."""


@dataclass(frozen=True)
class Role:
    name: str
    points: str
    places: int  # places still open


@dataclass(frozen=True)
class Event:
    title: str
    url: str
    status: str  # "open", "pending", "closed", or another word used in the feed
    time: str  # "20:00-22:00" in Myanmar time, or ""
    fees: tuple[tuple[str, str], ...]  # (who, amount); who is "" when everyone pays the same
    weekly: bool
    members_only: bool
    sessions: tuple[date, ...] = ()
    roles: tuple[Role, ...] = ()

    def next_session(self, now: datetime) -> Optional[date]:
        """First session that has not ended yet, in Myanmar time."""
        length = timedelta(days=1)  # no end time given: count the whole day
        if times := _TIMES.fullmatch(self.time):
            start = timedelta(hours=int(times[1]), minutes=int(times[2]))
            length = timedelta(hours=int(times[3]), minutes=int(times[4]))
            if length <= start:  # ends after midnight
                length += timedelta(days=1)
        for day in self.sessions:
            if now < datetime.combine(day, datetime.min.time(), MYANMAR_TIME) + length:
                return day
        return None


def _text(item: ElementTree.Element, name: str) -> str:
    return " ".join((item.findtext(name) or "").split())


def _parse_sessions(item: ElementTree.Element) -> tuple[date, ...]:
    days = []
    for session in item.findall(f"{_NS}session"):
        try:
            day = date.fromisoformat((session.text or "").strip())
        except ValueError:
            continue
        if 2000 <= day.year < 2100:  # a typo like 9999 would break the date arithmetic
            days.append(day)
    return tuple(sorted(days))


def _parse_roles(item: ElementTree.Element) -> tuple[Role, ...]:
    """Volunteer roles with open places."""
    roles = []
    for role in item.findall(f"{_NS}role"):
        name, points, places = (role.get(key, "").strip() for key in ("name", "points", "open"))
        if name and _POINTS.fullmatch(points) and _PLACES.fullmatch(places) and int(places) > 0:
            roles.append(Role(name, points, int(places)))
    return tuple(roles)


def _parse_item(item: ElementTree.Element, site: str) -> Optional[Event]:
    title, link = _text(item, "title"), _text(item, "link")
    # Never send members to another site.
    if not title or not link.startswith(site) or len(link) > MAX_LINK:
        return None
    fees = ((fee.get("who", "").strip(), (fee.text or "").strip())
            for fee in item.findall(f"{_NS}fee"))
    return Event(
        title=title,
        url=link,
        status=_text(item, f"{_NS}status").lower(),
        time=_text(item, f"{_NS}time"),
        fees=tuple(fee for fee in fees if fee[1]),
        weekly=_text(item, f"{_NS}weekly").lower() == "true",
        members_only=_text(item, f"{_NS}membersOnly").lower() == "true",
        sessions=_parse_sessions(item),
        roles=_parse_roles(item),
    )


def parse_feed(content: bytes, feed_url: str) -> tuple[Event, ...]:
    """Events in the feed, without ended and cancelled ones. Links must be on the feed's site."""
    site = urljoin(feed_url, "/")  # https://host/
    try:
        text = content.decode("utf-8-sig")
        if "<!DOCTYPE" in text:  # RSS needs none, and entities could blow up in memory
            raise EventsUnavailable("feed has a DOCTYPE")
        channel = ElementTree.fromstring(text).find("channel")
    except (UnicodeDecodeError, ElementTree.ParseError) as exc:
        raise EventsUnavailable(type(exc).__name__) from None
    if channel is None:
        raise EventsUnavailable("not an RSS feed")
    items = channel.findall("item")
    events = [event for item in items if (event := _parse_item(item, site))]
    if items and not events:
        raise EventsUnavailable("no readable events in the feed")
    if skipped := len(items) - len(events):
        log.warning("%d event%s skipped: no title or no usable link", skipped,
                    "" if skipped == 1 else "s")
    return tuple(event for event in events if event.status not in _HIDDEN)


class EventsClient:
    """Blocking reader. `session` is a requests.Session or a fake one."""

    def __init__(self, session, feed_url: str, timeout: tuple[float, float] = (3.0, 10.0),
                 budget: float = 15.0, clock: Callable[[], float] = time.monotonic):
        self._session = session
        self._url = feed_url
        self._timeout = timeout  # the site can take several seconds to wake up
        self._budget = budget  # seconds after which reading stops
        self._clock = clock

    def fetch(self) -> tuple[Event, ...]:
        deadline = self._clock() + self._budget
        try:
            # No redirects: the bot must never be sent to another site.
            with self._session.get(self._url, timeout=self._timeout, allow_redirects=False,
                                   stream=True) as response:
                if response.status_code != 200:
                    raise EventsUnavailable(f"HTTP {response.status_code}")
                content = self._read(response, deadline)
        except EventsUnavailable:
            raise
        except Exception as exc:  # the message may carry the URL
            raise EventsUnavailable(type(exc).__name__) from None
        return parse_feed(content, self._url)

    def _read(self, response, deadline: float) -> bytes:
        """The body, within the time and size limits. The read timeout alone only limits pauses."""
        content = bytearray()
        # read1 returns what has arrived, so the deadline is also checked during a slow trickle.
        while data := response.raw.read1(65536, decode_content=True):
            content += data
            if len(content) > MAX_FEED_BYTES:
                raise EventsUnavailable("feed too large")
            if self._clock() > deadline:
                raise EventsUnavailable("feed too slow")
        return bytes(content)


def feed_client(feed_url: str) -> EventsClient:
    return EventsClient(requests.Session(), feed_url)


class EventsDirectory:
    """Cached events: 10 minutes fresh, one refresh at a time, an old copy for up to 6 hours
    if the site is down, and 1 minute between failed attempts. No one waits over `max_wait`
    seconds for a refresh, however the site behaves."""

    def __init__(self, client: EventsClient, ttl: float = 600.0, stale_max: float = 6 * 3600.0,
                 retry_cooldown: float = 60.0, max_wait: float = 30.0,
                 clock: Callable[[], float] = time.monotonic):
        self._client = client
        self._max_wait = max_wait
        # Its own thread, so a hanging refresh cannot use up the ones the member sheet needs.
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="events")
        self._ttl = ttl
        self._stale_max = stale_max
        self._cooldown = retry_cooldown
        self._clock = clock
        self._lock = asyncio.Lock()
        self._events: Optional[tuple[Event, ...]] = None
        self._at = 0.0
        self._next_try: Optional[float] = None

    def _copy(self, max_age: float) -> Optional[tuple[Event, ...]]:
        if self._events is not None and self._clock() - self._at < max_age:
            return self._events
        return None

    async def upcoming(self) -> tuple[Event, ...]:
        fresh = self._copy(self._ttl)
        if fresh is not None:
            return fresh
        async with self._lock:
            fresh = self._copy(self._ttl)
            if fresh is not None:
                return fresh
            if self._next_try is None or self._clock() >= self._next_try:
                try:
                    refresh = asyncio.get_running_loop().run_in_executor(
                        self._thread, self._client.fetch)
                    self._events = await asyncio.wait_for(refresh, self._max_wait)
                    self._at = self._clock()
                    self._next_try = None
                    return self._events
                except (EventsUnavailable, asyncio.TimeoutError) as exc:
                    self._next_try = self._clock() + self._cooldown
                    log.warning("events refresh failed (%s)", str(exc) or type(exc).__name__)
            old = self._copy(self._stale_max)
            if old is None:
                raise EventsUnavailable("no recent copy")
            return old
