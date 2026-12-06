"""Read-only access to the members Google Sheet.

Exposure note: the sheet is the master members sheet, so a Viewer share exposes every
column. This module therefore (a) requests only the header row, the `tele_name` column
and the `expired_date` column, found by header name, (b) keeps only username -> date in
memory, and (c) never logs usernames, dates, or response bodies.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Optional

log = logging.getLogger("mmdt_bot.sheets")

SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
API = "https://sheets.googleapis.com/v4/spreadsheets"
COL_USER = "tele_name"
COL_EXPIRY = "expired_date"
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


def normalize_username(value: Optional[str]) -> str:
    s = (value or "").strip()
    if s.startswith("@"):
        s = s[1:].strip()
    return s.casefold()


def _normalize_header(cell: str) -> str:
    return "_".join((cell or "").strip().lower().split())


_DATE_FORMATS = ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d")


def parse_date(text: Optional[str]) -> Optional[date]:
    """DD-Mon-YYYY (web app format) or ISO 8601; None when blank or unreadable."""
    s = (text or "").strip()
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
        self._cols: Optional[tuple[int, int]] = None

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

    def _batch_get(self, ranges: list[str]) -> list[list[list[str]]]:
        params = [("ranges", r) for r in ranges] + [("majorDimension", "ROWS")]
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
    def _find_columns(header_row: list[str]) -> tuple[int, int]:
        names = [_normalize_header(c) for c in header_row]
        found = {}
        missing = []
        for wanted in (COL_USER, COL_EXPIRY):
            hits = [i for i, n in enumerate(names) if n == wanted]
            if len(hits) != 1:
                missing.append(wanted)  # missing or duplicated; only our own names logged
            else:
                found[wanted] = hits[0]
        if missing:
            raise HeaderError("header problem for: " + ", ".join(missing))
        return found[COL_USER], found[COL_EXPIRY]

    # -- snapshot ----------------------------------------------------------
    def fetch(self) -> dict[str, list[Optional[date]]]:
        """One batchGet: header row + the two needed columns. Returns username -> dates."""
        title = self._resolve_title()
        q = _quote_title(title)
        if self._cols is None:  # first use: learn column positions from the header only
            header = self._batch_get([f"{q}!1:1"])[0]
            self._cols = self._find_columns(header[0] if header else [])
        for _ in range(2):
            u, e = self._cols
            header, users, expiries = self._batch_get(
                [f"{q}!1:1", f"{q}!{column_letter(u)}:{column_letter(u)}",
                 f"{q}!{column_letter(e)}:{column_letter(e)}"]
            )
            now_cols = self._find_columns(header[0] if header else [])
            if now_cols == self._cols:
                break
            self._cols = now_cols  # columns were moved; refetch once with new positions
        else:
            raise SourceUnavailable("columns moved during refresh")

        def cell(rows: list[list[str]], i: int) -> str:
            return rows[i][0] if i < len(rows) and rows[i] else ""

        snapshot: dict[str, list[Optional[date]]] = {}
        total = max(len(users), len(expiries))
        for i in range(1, total):  # row 0 is the header
            key = normalize_username(cell(users, i))
            if key:
                snapshot.setdefault(key, []).append(parse_date(cell(expiries, i)))
        if not snapshot:
            raise SourceUnavailable("sheet has no member rows")
        log.info("sheet refreshed: %d usernames", len(snapshot))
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

    async def lookup(self, username: Optional[str]) -> Result:
        key = normalize_username(username)
        if not key:
            return NotRegistered()
        rows = (await self._snapshot_now()).get(key)
        if not rows:
            return NotRegistered()
        if len(set(rows)) > 1:
            log.warning("ambiguous member rows: count=%d", len(rows))  # no identifiers
            return Ambiguous()
        return NoDate() if rows[0] is None else Found(rows[0])
