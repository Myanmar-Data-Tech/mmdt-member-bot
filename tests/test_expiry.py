"""My expiry reply: Burmese wording, days left and the Myanmar calendar day. Fakes only."""
import asyncio
from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from handlers import expiry_callback, expiry_command, myanmar_today, reply_for
from sheets import Found
from tests.fakes import ALICE_EXPIRY_TEXT

TODAY = date(2026, 12, 28)
JOINED = date(2025, 12, 28)
GROUP = -1001
# /points comes early in the line: further along, phones can wrap it after the slash.
GROUP_TIP = (
    "💡 ပွိုင့်ကိုကြည့်ဖို့ /points ကို chat မှ ခေါ်ပြီး "
    "သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့်ကို ကြည့်နိုင်ပါတယ်ဗျာ။"
)
BUTTON_TIP = (
    "💡 ပွိုင့်ကိုကြည့်ဖို့ /points ကို chat မှ ခေါ်ပြီးဖြစ်စေ ဒါမှမဟုတ် "
    "⭐ My MMDT point ခလုတ်ကို နှိပ်ပြီးဖြစ်စေ သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့်ကို ကြည့်နိုင်ပါတယ်ဗျာ။"
)
TIPS = [(False, GROUP_TIP), (True, BUTTON_TIP)]


def ending_soon_context():
    ctx = Mock()
    directory = Mock(lookup=AsyncMock(return_value=Found(date(2027, 1, 9), JOINED)))
    ctx.application.bot_data = {"directory": directory, "allowed_groups": frozenset({GROUP})}
    return ctx


def test_active_membership_shows_the_date_and_days_left():
    assert reply_for(Found(date(2027, 4, 30), JOINED), TODAY) == (
        "📅 သင့်ရဲ့ MMDT Membership\n\n"
        "✅ သက်တမ်း 365 ရက် ရှိပါတယ်။\n"
        "⏳ လက်ကျန် 123 ရက် (30-Apr-2027) ကျန်ပါသေးတယ်ဗျာ။"
    )


@pytest.mark.parametrize("buttons, tip", TIPS)
@pytest.mark.parametrize("expires, days", [(date(2026, 12, 29), 1), (date(2027, 1, 27), 30)])
def test_membership_ending_soon_says_where_to_see_points(expires, days, buttons, tip):
    assert reply_for(Found(expires, JOINED), TODAY, buttons) == (
        "📅 သင့်ရဲ့ MMDT Membership\n\n"
        f"⚠️ {expires:%d-%b-%Y} အထိပဲ သက်တမ်းရှိပါတော့တယ်။\n"
        f"⏳ {days} ရက်ပဲ ကျန်ပါတော့တယ်။\n\n"
        + tip
    )


def test_31_days_left_is_not_ending_soon():
    assert "/points" not in reply_for(Found(date(2027, 1, 28), JOINED), TODAY)


@pytest.mark.parametrize("buttons, tip", TIPS)
def test_last_day_says_it_ends_today(buttons, tip):
    assert reply_for(Found(TODAY, JOINED), TODAY, buttons) == (
        "📅 သင့်ရဲ့ MMDT Membership\n\n"
        "⚠️ ဒီနေ့ (28-Dec-2026) သက်တမ်းကုန်ပါမယ်။\n\n"
        + tip
    )


@pytest.mark.parametrize("expires", [date(2026, 12, 27), date(2025, 3, 10)])
def test_expired_membership_points_to_the_admin_team(expires):
    assert reply_for(Found(expires, JOINED), TODAY) == (
        "📅 သင့်ရဲ့ MMDT Membership\n\n"
        f"❌ {expires:%d-%b-%Y} မှာ သက်တမ်းကုန်သွားပါပြီ။\n\n"
        "သက်တမ်းတိုးချင်ရင် Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
    )


@pytest.mark.parametrize("utc_hour, utc_minute, expected", [
    (17, 29, date(2026, 12, 31)),  # 23:59 in Myanmar
    (17, 30, date(2027, 1, 1)),    # 00:00 in Myanmar, still 31 December on the server
])
def test_today_is_the_myanmar_day_not_the_server_day(utc_hour, utc_minute, expected):
    now = datetime(2026, 12, 31, utc_hour, utc_minute, tzinfo=timezone.utc)
    assert myanmar_today(now) == expected


def test_reply_uses_the_myanmar_day_by_default():
    assert reply_for(Found(date(2027, 4, 30), date(2025, 11, 1))) == ALICE_EXPIRY_TEXT


@pytest.mark.parametrize("chat_type, chat_id, has_buttons, tip", [
    ("private", 1, True, BUTTON_TIP),
    ("supergroup", GROUP, False, GROUP_TIP),
])
def test_command_mentions_the_button_only_where_there_is_one(chat_type, chat_id, has_buttons, tip):
    update = Mock()
    update.effective_chat.type, update.effective_chat.id = chat_type, chat_id
    update.effective_user.username = "alice_fake"
    update.message.reply_text = AsyncMock()
    asyncio.run(expiry_command(update, ending_soon_context()))
    call = update.message.reply_text.call_args
    assert call.args[0].endswith(tip)
    assert (call.kwargs["reply_markup"] is not None) == has_buttons


@pytest.mark.parametrize("chat_type, chat_id, sender, tip", [
    ("private", 1, "edit_message_text", BUTTON_TIP),
    ("supergroup", GROUP, "reply_text", GROUP_TIP),
])
def test_tapping_my_expiry_uses_the_wording_for_that_chat(chat_type, chat_id, sender, tip):
    query = Mock(answer=AsyncMock(), edit_message_text=AsyncMock())
    query.from_user.username, query.from_user.id = "alice_fake", 42
    query.message.chat.type, query.message.chat.id = chat_type, chat_id
    query.message.reply_to_message = None
    query.message.reply_text = AsyncMock()
    asyncio.run(expiry_callback(Mock(callback_query=query), ending_soon_context()))
    sent = query.edit_message_text if sender == "edit_message_text" else query.message.reply_text
    assert sent.call_args.args[0].endswith(tip)
