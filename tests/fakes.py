"""Fake Sheets API for tests and the offline demo. All data here is made up."""
from __future__ import annotations

import re

HEADER = ["full_name", "email", "cohort_id", "tele_name", "first_joined_date",
          "latest_renew_date", "expired_date", "status"]

# Fake members. Names and emails exist only to prove they never leave the fake server.
ROWS = [
    ["Fake Person One", "one@example.invalid", "2026_04", "alice_fake", "01-Nov-2025", "", "30-Apr-2027", "active"],
    ["Fake Person Two", "two@example.invalid", "2026_04", "Bob_Fake", "01-Nov-2025", "", "2026-10-31", "active"],
    ["Fake Person Three", "three@example.invalid", "2026_04", "carol_fake", "01-Nov-2025", "", "", "active"],
    ["Fake Person Four", "four@example.invalid", "2026_04", "dave_fake", "01-Nov-2025", "", "1-Oct-2026", "active"],
    ["Fake Person Five", "five@example.invalid", "2026_04", "dupe_fake", "01-Nov-2025", "", "30-Apr-2027", "active"],
    ["Fake Person Six", "six@example.invalid", "2026_10", "dupe_fake", "01-Nov-2025", "", "31-Oct-2027", "active"],
    ["Fake Person Seven", "seven@example.invalid", "2026_04", "same_fake", "01-Nov-2025", "", "30-Apr-2027", "active"],
    ["Fake Person Eight", "eight@example.invalid", "2026_04", "same_fake", "01-Nov-2025", "", "30-Apr-2027", "active"],
    ["Fake Person Nine", "nine@example.invalid", "2026_04", "garbage_fake", "01-Nov-2025", "", "soon", "active"],
]
FAKE_PRIVATE_VALUES = [v for row in ROWS for i, v in enumerate(row) if i in (0, 1) and v]
GID = 2088530015
TITLE = "members"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body if body is not None else {}

    def json(self):
        return self._body


def _col(letter: str) -> int:
    n = 0
    for ch in letter:
        n = n * 26 + ord(ch) - 64
    return n - 1


class FakeSheetsSession:
    """Mimics metadata and values:batchGet; returns ONLY the ranges asked for."""

    def __init__(self, header=None, rows=None, gid=GID, title=TITLE):
        self.header = list(HEADER if header is None else header)
        self.rows = [list(r) for r in (rows if rows is not None else ROWS)]
        self.gid, self.title = gid, title
        self.fail_with: int | None = None  # status code to return instead of data
        self.metadata_calls = 0
        self.batch_calls: list[list[str]] = []

    def get(self, url, params=None, timeout=None):
        if self.fail_with:
            return Resp(self.fail_with)
        if url.endswith("/values:batchGet"):
            ranges = [v for k, v in params if k == "ranges"]
            self.batch_calls.append(ranges)
            return Resp(200, {"valueRanges": [self._range(r) for r in ranges]})
        self.metadata_calls += 1
        return Resp(200, {"sheets": [{"properties": {"sheetId": self.gid, "title": self.title}}]})

    def _range(self, rng: str) -> dict:
        m = re.fullmatch(r"'.*'!(1:1|([A-Z]+):([A-Z]+))", rng)
        assert m, f"unexpected range {rng}"  # the reader must never ask for anything wider
        grid = [self.header] + self.rows
        if m.group(1) == "1:1":
            return {"values": [self.header]}
        assert m.group(2) == m.group(3), "only single columns are allowed"
        c = _col(m.group(2))
        values = [[r[c]] if c < len(r) and r[c] != "" else [] for r in grid]
        while values and not values[-1]:
            values.pop()
        return {"values": values}
