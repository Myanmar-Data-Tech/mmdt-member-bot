"""Pace lines in the points reply: weeks left and events per week to reach the goal.

Fakes only, no network. "Today" is fixed by tests/conftest.py.
"""
import asyncio
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

import handlers
from handlers import points_reply_for
from sheets import MemberDirectory, PointsFound, SheetsClient
from tests.conftest import TODAY
from tests.fakes import GID, FakeSheetsSession
from tests.test_points import command_update, make_ctx, without_pace

PACE_START = "📅 သက်တမ်းကုန်ဖို့"


def in_days(n):
    return TODAY + timedelta(days=n)


def directory():
    return MemberDirectory(SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None))


@pytest.mark.parametrize("balance,days,deadline,pace", [
    # 7 events in 17 weeks: 17 // 7 = 2, so one event every 2 weeks (rounded down = safe).
    (13.0, 121, "17 ပတ်", "2 ပတ်မှာ တစ်ခါ Event 1 ခု"),
    # 7 events in 10 weeks: 10 // 7 = 1, so every week.
    (13.0, 70, "10 ပတ်", "အပတ်တိုင်း Event 1 ခု"),
    # 7 events in 5 weeks: 1.4 per week, rounded up to 2 (rounding down would fall short).
    (13.0, 35, "5 ပတ်", "တစ်ပတ်ကို Event 2 ခု"),
    (0.0, 28, "4 ပတ်", "တစ်ပတ်ကို Event 5 ခု တက်ရောက်ဖို့ လိုပါတယ်။ အချိန်မီဖို့ ခက်နိုင်"),  # above 4
    # 17 events in 2 weeks: 9 a week is above the limit, so the number comes with a warning.
    (3.0, 14, "2 ပတ်", "တစ်ပတ်ကို Event 9 ခု တက်ရောက်ဖို့ လိုပါတယ်။ အချိန်မီဖို့ ခက်နိုင်"),
    # 8 events in 2 weeks: exactly 4 a week, the limit itself, is still shown.
    (12.0, 14, "2 ပတ်", "တစ်ပတ်ကို Event 4 ခု"),
    # One event left: no per-week maths.
    (19.0, 121, "17 ပတ်", "သက်တမ်းမကုန်ခင် Event 1 ခု"),
    (19.5, 121, "17 ပတ်", "သက်တမ်းမကုန်ခင် Event 1 ခု"),
    # Under a week: days, and the total before expiry.
    (17.0, 3, "3 ရက် သာကျန်", "သက်တမ်းမကုန်ခင် Event 3 ခု"),
    (17.0, 0, "ဒီနေ့ နောက်ဆုံးရက်", "သက်တမ်းမကုန်ခင် Event 3 ခု"),
    (13.0, 3, "3 ရက် သာကျန်", "Event 7 ခု တက်ရောက်ဖို့ လိုပါတယ်။ အချိန်မီဖို့ ခက်နိုင်"),  # 7 in under a week
])
def test_pace_lines(balance, days, deadline, pace):
    text = points_reply_for(PointsFound(balance, in_days(days)))
    block = next(p for p in text.split("\n\n") if p.startswith(PACE_START))
    assert deadline in block and pace in block


@pytest.mark.parametrize("balance,after", [
    (13.0, "🎯 "),                                  # after the 🎯 points-needed line
    (0.0, "Membership သက်တမ်းတိုးဖို့ 20 ပွိုင့်"),    # zero: after "20 points needed"
    (19.5, "1 ပွိုင့်ရတဲ့ Event"),                   # one point or less: after that message
])
def test_pace_comes_right_after_the_points_needed_line(balance, after):
    original = points_reply_for(PointsFound(balance))
    text = points_reply_for(PointsFound(balance, in_days(121)))
    assert text != original
    assert without_pace(text) == original  # every original line is kept, in order
    lines = text.splitlines()
    needed = next(i for i, line in enumerate(lines) if line.startswith(after))
    assert lines[needed + 2].startswith(PACE_START)  # blank line, then the pace block


@pytest.mark.parametrize("balance,expires", [
    (13.0, in_days(-1)),    # already expired
    (13.0, None),           # no usable date
    (20.0, in_days(121)),   # goal reached
    (38.0, in_days(121)),   # above the goal
])
def test_no_pace_line_keeps_the_original_reply(balance, expires):
    assert points_reply_for(PointsFound(balance, expires)) == points_reply_for(PointsFound(balance))


def test_pace_never_falls_short():
    """Following the suggested pace always reaches the goal, for every combination."""
    for events in range(1, 21):
        for days in range(0, 400):
            text = handlers._pace(Decimal(events), in_days(days), TODAY)
            weeks = days // 7
            # The warning appears exactly when the weekly pace is above the limit.
            limit = handlers.MAX_EVENTS_PER_WEEK
            # In the last week the limit is scaled to the days left (today counts).
            hard = (events * 7 > limit * (days + 1)) if weeks == 0 else -(-events // weeks) > limit
            assert text.endswith(handlers.HARD_TO_REACH) == hard
            if m := re.search(r"သက်တမ်းမကုန်ခင် Event (\d+) ခု", text):
                assert int(m.group(1)) >= events
            elif "အပတ်တိုင်း" in text:
                assert weeks >= events
            elif m := re.search(r"(\d+) ပတ်မှာ တစ်ခါ", text):
                assert weeks // int(m.group(1)) >= events
            else:
                per_week = int(re.search(r"တစ်ပတ်ကို Event (\d+) ခု", text).group(1))
                assert per_week * weeks >= events


def test_lookup_points_carries_the_members_expiry():
    d = directory()
    assert asyncio.run(d.lookup_points("alice_fake")).expires == date(2027, 4, 30)
    assert asyncio.run(d.lookup_points("same_fake")).expires == date(2027, 4, 30)  # same on both rows
    assert asyncio.run(d.lookup_points("carol_fake")).expires is None  # blank date


def test_expiry_and_points_share_one_member_match(monkeypatch):
    # Both commands must ask _rows who the sender is, so a change there (e.g. matching by
    # Telegram ID) locks /points the same way as /expiry.
    d = directory()
    async def nobody(username, user_id):
        return None
    monkeypatch.setattr(d, "_rows", nobody)
    assert type(asyncio.run(d.lookup("alice_fake"))).__name__ == "NotRegistered"
    assert type(asyncio.run(d.lookup_points("alice_fake"))).__name__ == "NotRegistered"


def test_points_command_shows_pace_without_the_date():
    update = command_update(-1001, "supergroup", "alice_fake")  # 19 points, expires 30-Apr-2027
    asyncio.run(handlers.points_command(update, make_ctx()))
    text = update.message.reply_text.call_args[0][0]
    assert "📅 သက်တမ်းကုန်ဖို့ 17 ပတ် သာကျန်ပါတော့တယ်။" in text
    assert "30-Apr-2027" not in text


def test_expired_member_gets_no_pace_line():
    update = command_update(-1001, "supergroup", "bob_fake")  # 1 point, expired 31-Oct-2026
    asyncio.run(handlers.points_command(update, make_ctx()))
    assert PACE_START not in update.message.reply_text.call_args[0][0]


@pytest.mark.parametrize("events,days,hard", [
    (3, 0, True),    # 3 events on the last day: hard (was not flagged when a week counted as one)
    (4, 6, False),   # 4 events in the last 7 days (today counts): exactly the limit
    (5, 6, True),
    (2, 2, True),    # 2 events in 3 days: about 4.7 a week, above the limit
    (2, 3, False),   # 2 events in 4 days: 3.5 a week
])
def test_last_week_limit_uses_the_days_left(events, days, hard):
    text = handlers._pace(Decimal(events), in_days(days), TODAY)
    assert text.endswith(handlers.HARD_TO_REACH) == hard


def test_today_can_be_passed_in_without_the_clock():
    other_day = date(2027, 1, 1)
    text = points_reply_for(PointsFound(13.0, other_day + timedelta(days=35)), today=other_day)
    assert "📅 သက်တမ်းကုန်ဖို့ 5 ပတ်" in text


def test_pace_does_not_promise_full_points():
    text = points_reply_for(PointsFound(13.0, in_days(121)))
    assert "ပွိုင့်ပြည့်နိုင်ပါတယ်" in text and "ပွိုင့်ပြည့်ပါမယ်" not in text
