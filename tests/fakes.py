"""Fake Sheets API for tests and the offline demo. All data here is made up."""
from __future__ import annotations

import re

HEADER = ["id", "full_name", "email", "cohort_id", "tele_name", "country", "first_joined_date",
          "latest_renew_date", "expired_date", "status", "mem_points"]

NAN = float("nan")
INF = float("inf")


def _row(n, name, tele, expired, points, cohort="2026_04"):
    return [n, name, f"person{n}@example.invalid", cohort, tele, "Fakeland", "01-Nov-2025", "",
            expired, "active", points]


# Fake members. Names and emails exist only to prove they never leave the fake server.
ROWS = [
    _row(1, "Fake Person One", "alice_fake", "30-Apr-2027", 19.0),
    _row(2, "Fake Person Two", "Bob_Fake", "2026-10-31", "1.0"),
    _row(3, "Fake Person Three", "carol_fake", "", 1.5),
    _row(4, "Fake Person Four", "dave_fake", "1-Oct-2026", ""),
    _row(5, "Fake Person Five", "dupe_fake", "30-Apr-2027", 5.0),
    _row(6, "Fake Person Six", "dupe_fake", "31-Oct-2027", 6.0, "2026_10"),
    _row(7, "Fake Person Seven", "same_fake", "30-Apr-2027", 3.0),
    _row(8, "Fake Person Eight", "same_fake", "30-Apr-2027", "3.0"),
    _row(9, "Fake Person Nine", "garbage_fake", "soon", "lots"),
    # Real date cells arrive as serial numbers with UNFORMATTED_VALUE (46507.0 = 2027-04-30).
    _row(10, "Fake Person Ten", "serial_fake", 46507, 7),
    _row(11, "Fake Person Eleven", "serial_frac_fake", 46507.75, " 2.5 "),
    _row(12, "Fake Person Twelve", "iso_fake", "2027-04-30T23:59:59Z", "19.0"),
    # Ambiguous: 10/11/2026 is 10 Nov or 11 Oct. Must never be guessed.
    _row(13, "Fake Person Thirteen", "slash_fake", "10/11/2026", -4),
    _row(14, "Fake Person Fourteen", 12345, "30-Apr-2027", "inf"),
    # Same date, different points on two rows.
    _row(15, "Fake Person Fifteen", "dupe_pts_fake", "30-Apr-2027", 10.0),
    _row(16, "Fake Person Sixteen", "Dupe_Pts_Fake", "30-Apr-2027", 11.0),
    _row(17, "Fake Person Seventeen", "ws_pts_fake", "30-Apr-2027", "   "),
    _row(18, "Fake Person Eighteen", "nan_fake", "30-Apr-2027", NAN),
    _row(19, "Fake Person Nineteen", "inf_fake", "30-Apr-2027", INF),
    _row(20, "Fake Person Twenty", "neg_fake", "30-Apr-2027", "-3"),
    _row(21, "Fake Person TwentyOne", "nan_text_fake", "30-Apr-2027", "NaN"),
    _row(22, "Fake Person TwentyTwo", "zero_fake", "30-Apr-2027", 0),
    _row(23, "Fake Person TwentyThree", "one_fake", "30-Apr-2027", 1.0),
    _row(24, "Fake Person TwentyFour", "past_fake", "10-Mar-2025", 4.0),
    _row(25, "Fake Person TwentyFive", "bool_fake", "30-Apr-2027", True),
    _row(26, "Fake Person TwentySix", "text_dec_fake", "30-Apr-2027", "1.50"),
]
# Names and emails of the fake members (must never appear in replies or logs).
FAKE_PRIVATE_VALUES = [v for row in ROWS for i, v in enumerate(row) if i in (1, 2) and v]
GID = 123456789
TITLE = "members"

CLUBS_GID = 987654321
CLUBS_HEADER = ["club", "contact_name", "contact_username"]
CLUBS_ROWS = [  # made-up facilitators; IdeaSpace has none on purpose
    ["MindSpace Club", "Fake Host One", "@host_one_fake"],
    ["mindspace", "Fake Host Two", "host_two_fake"],
    ["Reading Club", "Fake Host Three", "not a username"],
    ["reading", "", "@host_four_fake"],
    ["reading", "", ""],
    ["Unknown Club", "Fake Host Five", "@host_five_fake"],
]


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
        self.batch_params: list[dict] = []

    def get(self, url, params=None, timeout=None):
        if self.fail_with:
            return Resp(self.fail_with)
        if url.endswith("/values:batchGet"):
            ranges = [v for k, v in params if k == "ranges"]
            self.batch_calls.append(ranges)
            self.batch_params.append({k: v for k, v in params if k != "ranges"})
            if any(not r.startswith(f"'{self.title}'!") for r in ranges):
                return Resp(400)  # like the real API: unknown tab name in a range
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
