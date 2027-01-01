"""Read-only access to the members Google Sheet.

Exposure note: the sheet is the master members sheet, so a Viewer share exposes every
column. This module therefore (a) requests only the header row and the `tele_name`,
`expired_date`, `mem_points` and optional `tele_id` columns, found by header name, (b) keeps
only Telegram ID or username -> (date, points) in memory, and (c) never logs usernames,
ids, dates, points or response bodies.
"""
from __future__ import annotations

import asyncio
import logging
import math
import random
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

log = logging.getLogger("mmdt_bot.sheets")

SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
API = "https://sheets.googleapis.com/v4/spreadsheets"
COL_USER = "tele_name"
COL_EXPIRY = "expired_date"
COL_POINTS = "mem_points"
COL_ID = "tele_id"  # optional
# Sender ids that are not one person: GroupAnonymousBot (anonymous admin), the channel bot
# (a channel posting as itself) and Telegram's service account (linked-channel posts).
SHARED_SENDER_IDS = frozenset({1087968824, 136817688, 777000})
_WANTED = (COL_USER, COL_EXPIRY, COL_POINTS)
_RETRY_STATUS = {429, 500, 502, 503, 504}


class SourceUnavailable(Exception):
    """The sheet cannot be read right now. Messages never contain member data."""


class HeaderError(SourceUnavailable):
    """The header row does not contain the expected columns exactly once."""


@dataclass(frozen=True)
class Found:
    expires: date


@dataclass(frozen=True)
class NotRegistered:
    pass


@dataclass(frozen=True)
class NoDate:  # registered, but expired_date is blank or unreadable
    pass


@dataclass(frozen=True)
class Ambiguous:  # same username on several rows with different expired_date
    pass


Result = Found | NotRegistered | NoDate | Ambiguous


@dataclass(frozen=True)
class PointsFound:
    points: float  # finite and >= 0
    # The member's expiry date, for the pace line in the points reply. None when blank,
    # unreadable or different across the member's rows. Left out of ==, so a result still
    # equals PointsFound(points); an == check therefore cannot catch a wrong date, so
    # tests check .expires directly.
    expires: Optional[date] = field(default=None, compare=False)


@dataclass(frozen=True)
class NoPoints:  # registered, but mem_points is blank or not a valid number
    pass


PointsResult = PointsFound | NotRegistered | NoPoints | Ambiguous

_NUMBER_TEXT = re.compile(r"\d+(\.\d+)?")


def parse_points(value: Any) -> Optional[float]:
    """mem_points cell: a number or numeric text such as "19.0". Else None.

    Blank, non-numeric text, booleans, NaN/inf and negative values are None.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        s = value.strip()
        if not _NUMBER_TEXT.fullmatch(s):
            return None
        number = float(s)
    else:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _text(value: Any) -> str:
    """Cell value -> str. UNFORMATTED_VALUE can return numbers and booleans."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def normalize_username(value: Any) -> str:
    s = _text(value).strip()
    if s.startswith("@"):
        s = s[1:].strip()
    return s.casefold()


def parse_id(value: Any) -> Optional[int]:
    """tele_id cell: None if blank, 0 (nobody's ID) if it is not one person's ID."""
    if value is None or not str(value).strip():
        return None
    s = _text(value).strip()
    n = int(s) if s.isdecimal() else 0
    return 0 if n in SHARED_SENDER_IDS else n


def _cell(rows: list[list[Any]], i: int) -> Any:
    return rows[i][0] if i < len(rows) and rows[i] else ""


def _row_keys(users: list[list[Any]], ids: list[list[Any]]) -> dict[int, str | int]:
    """Row number -> who it answers: its saved Telegram ID, or else its username.

    Rows that answer nobody are left out: an unreadable ID, or a username that has an ID on
    another row.
    """
    rows = range(1, max(len(users), len(ids)))  # row 0 is the header
    names = {i: normalize_username(_cell(users, i)) for i in rows}
    saved = {i: parse_id(_cell(ids, i)) for i in rows}
    locked = {names[i] for i in rows if saved[i] is not None}
    keys = {i: ("" if names[i] in locked else names[i]) if saved[i] is None else saved[i] for i in rows}
    return {i: key for i, key in keys.items() if key}


def _normalize_header(cell: Any) -> str:
    return "_".join(_text(cell).strip().lower().split())


_DATE_FORMATS = ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d")
_SERIAL_EPOCH = date(1899, 12, 30)  # Google Sheets / Excel serial day 0


def _from_serial(value: float) -> Optional[date]:
    if not math.isfinite(value) or value < 0 or value > 80000:
        return None
    d = _SERIAL_EPOCH + timedelta(days=int(value))  # integer part only
    return d if 2000 <= d.year <= 2100 else None


def parse_date(value: Any) -> Optional[date]:
    """A date cell: serial number (real date cells), DD-Mon-YYYY or ISO 8601 text.

    Anything else (blank, slash dates such as 10/11/2026 which are ambiguous, words,
    booleans, out-of-range serials) is None, which the bot answers with the admin-contact
    message. Numeric strings are not treated as serials.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _from_serial(float(value))
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    try:  # ISO datetime such as 2026-10-31T23:59:59Z or with an offset
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _quote_title(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


class SheetsClient:
    """Blocking client. `session` needs `.get(url, params=..., timeout=...)`."""

    def __init__(
        self,
        session,
        sheet_id: str,
        gid: int,
        timeout: tuple[float, float] = (5.0, 15.0),
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._session = session
        self._sheet_id = sheet_id
        self._gid = gid
        self._timeout = timeout
        self._sleep = sleep
        self._title: Optional[str] = None
        self._cols: Optional[tuple[int, ...]] = None

    # -- HTTP -------------------------------------------------------------
    def _get(self, url: str, params) -> dict:
        last = "request failed"
        for attempt in range(2):
            try:
                resp = self._session.get(url, params=params, timeout=self._timeout)
            except Exception as exc:  # network/auth errors; message may carry URLs
                last = type(exc).__name__
            else:
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        raise SourceUnavailable("invalid JSON from Sheets API") from None
                last = f"HTTP {resp.status_code}"
                if resp.status_code not in _RETRY_STATUS:
                    break
            if attempt == 0:
                self._sleep(0.5 + random.random())
        raise SourceUnavailable(last)

    def _batch_get(self, ranges: list[str]) -> list[list[list[Any]]]:
        params = [("ranges", r) for r in ranges] + [
            ("majorDimension", "ROWS"),
            ("valueRenderOption", "UNFORMATTED_VALUE"),  # real date cells arrive as serials
            ("dateTimeRenderOption", "SERIAL_NUMBER"),
        ]
        data = self._get(f"{API}/{self._sheet_id}/values:batchGet", params)
        out = [vr.get("values", []) for vr in data.get("valueRanges", [])]
        if len(out) != len(ranges):
            raise SourceUnavailable("unexpected Sheets API response shape")
        return out

    # -- metadata and header ---------------------------------------------
    def _resolve_title(self) -> str:
        if self._title:
            return self._title
        data = self._get(
            f"{API}/{self._sheet_id}",
            {"fields": "sheets.properties(sheetId,title)"},
        )
        for sheet in data.get("sheets", []):
            props = sheet.get("properties", {})
            if props.get("sheetId") == self._gid and props.get("title"):
                self._title = props["title"]
                return self._title
        raise SourceUnavailable("tab with the configured gid not found")

    @staticmethod
    def _find_columns(header_row: list[Any]) -> tuple[int, ...]:
        names = [_normalize_header(c) for c in header_row]
        found = {}
        missing = []
        for wanted in (*_WANTED, COL_ID):
            hits = [i for i, n in enumerate(names) if n == wanted]
            if wanted == COL_ID and not hits:
                continue
            if len(hits) != 1:
                missing.append(wanted)  # missing or duplicated; only our own names logged
            else:
                found[wanted] = hits[0]
        if missing:
            raise HeaderError("header problem for: " + ", ".join(missing))
        return tuple(found.values())  # same order as the loop; tele_id last, if present

    # -- snapshot ----------------------------------------------------------
    def fetch(self) -> dict[str | int, list[tuple[Optional[date], Optional[float]]]]:
        """One batchGet: header row + the needed columns.

        Returns key -> [(expiry date, points)] with one entry per row. The key is the saved
        Telegram ID (int) if the row has one, so its username alone no longer matches;
        otherwise it is the username (str). See _row_keys.

        Any failure forgets the cached tab title and column positions, so a renamed tab
        or moved column is re-resolved by the next refresh instead of failing forever.
        """
        try:
            return self._fetch()
        except SourceUnavailable:
            self._title = None
            self._cols = None
            raise

    def _fetch(self) -> dict[str | int, list[tuple[Optional[date], Optional[float]]]]:
        started = time.monotonic()
        title = self._resolve_title()
        q = _quote_title(title)
        if self._cols is None:  # first use: learn column positions from the header only
            header = self._batch_get([f"{q}!1:1"])[0]
            self._cols = self._find_columns(header[0] if header else [])
        for _ in range(2):
            header, users, expiries, points, *ids = self._batch_get(
                [f"{q}!1:1"] + [f"{q}!{column_letter(c)}:{column_letter(c)}" for c in self._cols]
            )
            now_cols = self._find_columns(header[0] if header else [])
            if now_cols == self._cols:
                break
            self._cols = now_cols  # columns were moved; refetch once with new positions
        else:
            raise SourceUnavailable("columns moved during refresh")

        snapshot: dict[str | int, list[tuple[Optional[date], Optional[float]]]] = {}
        for i, key in _row_keys(users, *ids or [[]]).items():
            snapshot.setdefault(key, []).append(
                (parse_date(_cell(expiries, i)), parse_points(_cell(points, i)))
            )
        bad_ids = sum(parse_id(row[0]) == 0 for row in ids[0][1:] if row) if ids else 0
        if bad_ids:
            log.warning("%d tele_id cells are not valid IDs; those rows match nobody", bad_ids)
        if not snapshot:
            raise SourceUnavailable("sheet has no member rows")
        duration_ms = int((time.monotonic() - started) * 1000)
        log.info("sheet refreshed: %d usernames in %dms", len(snapshot), duration_ms)
        return snapshot


class _AdcSession:
    """Application Default Credentials session, created on first use. No key files."""

    def __init__(self):
        self._session = None

    def get(self, url, params=None, timeout=None):
        if self._session is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession

            credentials, _ = google.auth.default(scopes=[SCOPE])
            self._session = AuthorizedSession(credentials)
        return self._session.get(url, params=params, timeout=timeout)


def adc_client(sheet_id: str, gid: int) -> SheetsClient:
    return SheetsClient(_AdcSession(), sheet_id, gid)


class MemberDirectory:
    """Async lookups over a cached snapshot: 60 s fresh, single-flight refresh,
    stale data served for up to 15 minutes if refreshing fails."""

    def __init__(
        self,
        client: SheetsClient,
        ttl: float = 60.0,
        stale_max: float = 900.0,
        retry_cooldown: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._ttl = ttl
        self._stale_max = stale_max
        self._cooldown = retry_cooldown
        self._clock = clock
        self._lock = asyncio.Lock()
        self._snapshot: Optional[dict] = None
        self._at = 0.0
        self._next_try = 0.0

    async def _snapshot_now(self) -> dict:
        if self._snapshot is not None and self._clock() - self._at < self._ttl:
            return self._snapshot
        async with self._lock:
            now = self._clock()
            if self._snapshot is not None and now - self._at < self._ttl:
                return self._snapshot
            usable_stale = self._snapshot is not None and now - self._at <= self._stale_max
            if usable_stale and now < self._next_try:
                return self._snapshot
            try:
                snap = await asyncio.to_thread(self._client.fetch)
            except SourceUnavailable as exc:
                self._next_try = now + self._cooldown
                log.warning("sheet refresh failed (%s); stale_available=%s", exc, usable_stale)
                if usable_stale:
                    return self._snapshot
                raise
            self._snapshot, self._at = snap, self._clock()
            return snap

    async def _rows(self, username: Optional[str], user_id: Optional[int]) -> Optional[list]:
        """The sender's (date, points) rows from one snapshot read; None if not listed.
        The only place that decides which rows belong to the sender, for every command."""
        key = normalize_username(username)
        if not key and user_id is None:
            return None
        snap = await self._snapshot_now()
        rows = snap.get(user_id) or snap.get(key)
        return list(rows) if rows else None

    async def lookup(self, username: Optional[str], user_id: Optional[int] = None) -> Result:
        rows = await self._rows(username, user_id)
        values = [expires for expires, _ in rows] if rows else None
        if values is None:
            return NotRegistered()
        if len(set(values)) > 1:
            log.warning("ambiguous member rows: count=%d", len(values))  # no identifiers
            return Ambiguous()
        return NoDate() if values[0] is None else Found(values[0])

    async def lookup_points(
        self, username: Optional[str], user_id: Optional[int] = None
    ) -> PointsResult:
        # One read, so the points and the date always come from the same refresh.
        rows = await self._rows(username, user_id)
        if not rows:
            return NotRegistered()
        if len({points for _, points in rows}) > 1:
            log.warning("ambiguous member rows: count=%d", len(rows))  # no identifiers
            return Ambiguous()
        points = rows[0][1]
        if points is None:
            return NoPoints()
        dates = {expires for expires, _ in rows}
        return PointsFound(points, dates.pop() if len(dates) == 1 else None)
