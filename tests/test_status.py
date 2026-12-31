"""/status: expiry and points in one direct-message reply. Fakes only, no network."""
import asyncio
import logging
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import Application, CommandHandler

import handlers
from handlers import NOT_REGISTERED, STATUS_IN_DM, TRY_LATER, status_reply_for
from sheets import (Ambiguous, Found, MemberDirectory, NoDate, NoPoints, NotRegistered,
                    PointsFound, SheetsClient, SourceUnavailable)
from tests.fakes import FAKE_PRIVATE_VALUES, GID, FakeSheetsSession

GROUP, OTHER, USER = -1001, -1999, 42
TODAY = date(2027, 3, 1)


def ask(chat_id=USER, chat_type="private", username="alice_fake", directory=None):
    """Run /status and return the reply_text mock."""
    if directory is None:
        directory = MemberDirectory(
            SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None))
    update, ctx = Mock(), Mock()
    update.effective_chat.id, update.effective_chat.type = chat_id, chat_type
    update.effective_user.id, update.effective_user.username = USER, username
    update.message.reply_text = AsyncMock()
    ctx.bot.username = "fake_member_bot"
    ctx.application.bot_data = {"directory": directory, "allowed_groups": frozenset({GROUP})}
    asyncio.run(handlers.status_command(update, ctx))
    return update.message.reply_text


def test_dm_shows_date_and_points_but_nothing_private(caplog):
    with caplog.at_level(logging.INFO):
        sent = ask().call_args
    text = sent.args[0]
    assert "30-Apr-2027" in text and "19/20" in text and "<b>1 ပွိုင့်</b>" in text
    assert sent.kwargs["parse_mode"] == "HTML"
    assert sent.kwargs["reply_markup"] == handlers.keyboard()
    for private in FAKE_PRIVATE_VALUES + ["alice_fake", "active", "2026_04", "01-Nov-2025"]:
        assert private not in text
        assert private not in caplog.text
    assert "30-Apr-2027" not in caplog.text


@pytest.mark.parametrize("username", ["alice_fake", "nobody_here", None])
def test_group_only_points_to_the_dm_without_lookup(username):
    directory = Mock()  # awaiting any lookup on a plain Mock would raise
    sent = ask(GROUP, "supergroup", username, directory).call_args
    assert sent.args[0] == STATUS_IN_DM
    button = sent.kwargs["reply_markup"].inline_keyboard[0][0]
    assert button.url == "https://t.me/fake_member_bot"
    directory.lookup.assert_not_called()
    directory.lookup_points.assert_not_called()


def test_unregistered_group_is_silent():
    ask(OTHER, "supergroup", directory=Mock()).assert_not_called()


@pytest.mark.parametrize("username", ["nobody_here", None])
def test_unlisted_or_missing_username_is_not_registered(username):
    sent = ask(username=username).call_args
    assert sent.args[0] == NOT_REGISTERED
    assert sent.kwargs["parse_mode"] is None  # plain text


@pytest.mark.parametrize("exc", [SourceUnavailable("x"), RuntimeError("boom")])
@pytest.mark.parametrize("failing", ["lookup", "lookup_points"])
def test_fault_in_either_lookup_says_try_later(exc, failing):
    directory = Mock()
    directory.lookup = AsyncMock(return_value=Found(TODAY))
    directory.lookup_points = AsyncMock(return_value=PointsFound(1.0))
    setattr(directory, failing, AsyncMock(side_effect=exc))
    sent = ask(directory=directory).call_args
    assert sent.args[0] == TRY_LATER
    assert sent.kwargs["parse_mode"] is None  # plain text


@pytest.mark.parametrize("expires,line", [
    (date(2027, 4, 1), "📅 သက်တမ်းကုန်ရက်: 01-Apr-2027 (31 ရက် ကျန်)"),
    (date(2027, 3, 31), "⚠️ သက်တမ်းကုန်ရက်: 31-Mar-2027 (30 ရက် ကျန်)"),
    (date(2027, 3, 2), "⚠️ သက်တမ်းကုန်ရက်: 02-Mar-2027 (1 ရက် ကျန်)"),
    (TODAY, "⚠️ သက်တမ်းကုန်ရက်: 01-Mar-2027 (ဒီနေ့ နောက်ဆုံးရက်ပါ)"),
    (date(2027, 2, 28), "❌ သက်တမ်းကုန်ရက်: 28-Feb-2027 (သက်တမ်းကုန်ပြီး 1 ရက် ရှိပါပြီ)"),
])
def test_expiry_line(expires, line):
    assert line in status_reply_for(Found(expires), PointsFound(5.0), TODAY).split("\n")


@pytest.mark.parametrize("points,shown,needed", [
    (0.0, "0/20", "20"), (14.5, "14.5/20", "5.5"), (19.99, "19.99/20", "0.01"),
    (20.0, "20/20", None), (23.0, "23", None),
])
def test_points_lines(points, shown, needed):
    lines = status_reply_for(Found(TODAY), PointsFound(points), TODAY).split("\n")
    assert f"⭐ Points: {shown}" in lines
    if needed:
        assert f"<b>{needed} ပွိုင့်</b>" in lines[-1]
    else:
        assert lines[-1].startswith("✅")


@pytest.mark.parametrize("expiry", [NoDate(), Ambiguous()])
def test_missing_date_still_shows_points_and_admin_contact(expiry):
    text = status_reply_for(expiry, PointsFound(5.0), TODAY)
    assert "5/20" in text and "ရှာမတွေ့ပါ" in text and "Admin Team" in text


@pytest.mark.parametrize("points", [NoPoints(), Ambiguous()])
def test_missing_points_still_shows_date_and_admin_contact(points):
    text = status_reply_for(Found(TODAY), points, TODAY)
    assert "01-Mar-2027" in text and "ရှာမတွေ့ပါ" in text and "Admin Team" in text
    assert "🎯" not in text and "✅" not in text


def test_not_registered_result():
    assert status_reply_for(NotRegistered(), NotRegistered(), TODAY) == NOT_REGISTERED


@pytest.mark.parametrize("expires,icon", [(date(2026, 12, 27), "❌"), (date(2026, 12, 28), "⚠️")])
def test_status_uses_the_myanmar_day_by_default(expires, icon):
    """conftest.py fixes myanmar_today() at 28-Dec-2026; test_expiry.py covers the timezone."""
    assert f"{icon} သက်တမ်းကုန်ရက်" in status_reply_for(Found(expires), PointsFound(5.0))


def test_command_is_registered():
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    commands = {c: h.callback for h in app.handlers[0] if isinstance(h, CommandHandler)
                for c in h.commands}
    assert commands["status"] is handlers.status_command
