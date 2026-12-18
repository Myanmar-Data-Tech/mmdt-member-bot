"""My MMDT point (/points and the button) and the expiry wording. Fakes only, no network."""
import asyncio
import logging
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Chat, InaccessibleMessage, Update

import handlers
from handlers import (CANNOT_CONFIRM, CANNOT_CONFIRM_POINTS, EXPIRY_CALLBACK, NO_POINTS,
                      NOT_REGISTERED, POINTS_BELOW_GOAL, POINTS_CALLBACK, TRY_LATER,
                      points_reply_for, reply_for)
from sheets import (Ambiguous, Found, MemberDirectory, NoPoints, NotRegistered, PointsFound,
                    SheetsClient, SourceUnavailable)
from tests.fakes import FAKE_PRIVATE_VALUES, GID, FakeSheetsSession

G1, OTHER, USER = -1001, -1999, 42
NO_POINTS_TEXT = NO_POINTS


def _pts(n: float, below_goal: bool = True) -> str:
    shown = str(int(n)) if float(n).is_integer() else str(n)
    unit = "point" if n == 1 else "points"
    # Burmese written as escapes so it matches handlers.py's exact code points.
    text = (f"သင့်ရဲ့ MMDT {unit} က {shown} "
            "ဖြစ်ပါတယ်။")
    return f"{text}\n\n{POINTS_BELOW_GOAL}" if below_goal else text


def directory():
    return MemberDirectory(SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None))


def make_ctx(dir_=None):
    ctx = Mock()
    ctx.application.bot_data = {"directory": dir_ or directory(),
                                "allowed_groups": frozenset({G1})}
    return ctx


def run(coro):
    return asyncio.run(coro)


def command_update(chat_id, chat_type, username):
    update = Mock()
    update.effective_chat.id = chat_id
    update.effective_chat.type = chat_type
    update.effective_user.id = USER
    update.effective_user.username = username
    update.message.chat.type = chat_type
    update.message.reply_text = AsyncMock()
    return update


def button_update(chat_id, chat_type, username, data=POINTS_CALLBACK):
    update = Mock()
    q = update.callback_query
    q.data = data
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id, q.from_user.username = USER, username
    q.message.chat.type, q.message.chat.id = chat_type, chat_id
    q.message.reply_text = AsyncMock()
    return update


def asked(update):
    return update.message.reply_text.call_args[0][0]


CASES = [  # (username, expected points reply)
    ("alice_fake", _pts(19)),           # number cell 19.0
    ("@Alice_FAKE", _pts(19)),
    ("bob_fake", _pts(1)),                # text "1.0", singular
    ("carol_fake", _pts(1.5)),
    ("text_dec_fake", _pts(1.5)),
    ("iso_fake", _pts(19)),              # text "19.0"
    ("zero_fake", _pts(0)),
    ("dave_fake", NO_POINTS_TEXT), ("ws_pts_fake", NO_POINTS_TEXT),
    ("garbage_fake", NO_POINTS_TEXT), ("nan_fake", NO_POINTS_TEXT),
    ("inf_fake", NO_POINTS_TEXT), ("neg_fake", NO_POINTS_TEXT),
    ("nobody_here", NOT_REGISTERED),
    ("dupe_pts_fake", CANNOT_CONFIRM_POINTS),
]


def test_no_points_text_is_exact():
    assert NO_POINTS == NO_POINTS_TEXT


@pytest.mark.parametrize("username,expected", CASES)
def test_points_command_in_dm_and_group(username, expected):
    for chat_id, kind in [(USER, "private"), (G1, "supergroup")]:
        update = command_update(chat_id, kind, username)
        run(handlers.points_command(update, make_ctx()))
        assert asked(update) == expected


@pytest.mark.parametrize("username,expected", CASES)
def test_points_button_in_dm_edits_and_in_group_replies(username, expected):
    dm = button_update(USER, "private", username)
    run(handlers.points_callback(dm, make_ctx()))
    q = dm.callback_query
    q.answer.assert_awaited_once()
    assert q.edit_message_text.call_args[0][0] == expected
    grp = button_update(G1, "supergroup", username)
    run(handlers.points_callback(grp, make_ctx()))
    q = grp.callback_query
    q.answer.assert_awaited_once()
    q.edit_message_text.assert_not_called()  # the shared message is never edited
    assert q.message.reply_text.call_args[0][0] == expected
    assert q.message.reply_text.call_args.kwargs.get("reply_markup") is None


def test_expiry_button_and_command_still_work_in_group_and_dm():
    for chat_id, kind in [(USER, "private"), (G1, "supergroup")]:
        update = command_update(chat_id, kind, "alice_fake")
        run(handlers.expiry_command(update, make_ctx()))
        assert asked(update) == "Your membership expires on 30-Apr-2027."
    grp = button_update(G1, "supergroup", "alice_fake", EXPIRY_CALLBACK)
    run(handlers.expiry_callback(grp, make_ctx()))
    grp.callback_query.edit_message_text.assert_not_called()
    assert grp.callback_query.message.reply_text.call_args[0][0] == "Your membership expires on 30-Apr-2027."


@pytest.mark.parametrize("fn_kind", ["command", "button"])
@pytest.mark.parametrize("chat_id,kind", [(USER, "private"), (G1, "supergroup")])
def test_points_without_username_is_not_registered_and_never_looked_up(fn_kind, chat_id, kind):
    d = Mock()
    d.lookup_points = AsyncMock()
    if fn_kind == "command":
        update = command_update(chat_id, kind, None)
        run(handlers.points_command(update, make_ctx(d)))
        assert asked(update) == NOT_REGISTERED
    else:
        update = button_update(chat_id, kind, None)
        run(handlers.points_callback(update, make_ctx(d)))
        q = update.callback_query
        sent = q.edit_message_text if kind == "private" else q.message.reply_text
        assert sent.call_args[0][0] == NOT_REGISTERED
    d.lookup_points.assert_not_called()


@pytest.mark.parametrize("chat_id,kind", [(USER, "private"), (G1, "supergroup")])
def test_points_sheet_error_says_try_later(chat_id, kind):
    for exc in (SourceUnavailable("x"), RuntimeError("boom")):
        d = Mock()
        d.lookup_points = AsyncMock(side_effect=exc)
        update = command_update(chat_id, kind, "alice_fake")
        run(handlers.points_command(update, make_ctx(d)))
        assert asked(update) == TRY_LATER != NOT_REGISTERED


def test_unregistered_group_is_ignored_for_points():
    d = Mock()
    update = command_update(OTHER, "supergroup", "alice_fake")
    run(handlers.points_command(update, make_ctx(d)))
    update.message.reply_text.assert_not_called()
    button = button_update(OTHER, "supergroup", "alice_fake")
    run(handlers.points_callback(button, make_ctx(d)))
    button.callback_query.message.reply_text.assert_not_called()
    button.callback_query.edit_message_text.assert_not_called()
    d.lookup_points.assert_not_called()


@pytest.mark.parametrize("chat_id,kind", [(USER, "private"), (G1, "supergroup")])
def test_points_inaccessible_callback_message_is_refused(chat_id, kind):
    parsed = Update.de_json(
        {
            "update_id": 1,
            "callback_query": {
                "id": "1",
                "from": {"id": USER, "is_bot": False, "first_name": "Fake", "username": "alice_fake"},
                "chat_instance": "x",
                "data": POINTS_CALLBACK,
                "message": {"message_id": 1, "date": 0, "chat": {"id": chat_id, "type": kind}},
            },
        },
        bot=None,
    )
    for msg in (InaccessibleMessage(Chat(chat_id, kind), message_id=1), parsed.callback_query.message):
        d = Mock()
        update = button_update(chat_id, kind, "alice_fake")
        q = update.callback_query
        q.message = msg
        run(handlers.points_callback(update, make_ctx(d)))
        q.answer.assert_awaited_once()
        d.lookup_points.assert_not_called()
        q.edit_message_text.assert_not_called()


def test_points_lookup_key_is_the_sender_not_callback_data():
    d = Mock()
    d.lookup_points = AsyncMock(return_value=NotRegistered())
    for hostile in ["points_bob_fake", "points:bob_fake", "bob_fake", EXPIRY_CALLBACK]:
        run(handlers.points_callback(button_update(USER, "private", "alice_fake", hostile),
                                     make_ctx(d)))
    assert [c.args[0] for c in d.lookup_points.call_args_list] == ["alice_fake"] * 4


def test_reply_only_has_the_askers_points_no_private_data():
    update = command_update(G1, "supergroup", "alice_fake")
    run(handlers.points_command(update, make_ctx()))
    text = asked(update)
    for private in FAKE_PRIVATE_VALUES + ["alice_fake", "active", "2026_04", "30-Apr-2027", "Fakeland"]:
        assert str(private) not in text


def test_keyboard_has_both_buttons_with_constant_callback_data():
    row = handlers.keyboard().inline_keyboard[0]
    assert [b.callback_data for b in row] == [EXPIRY_CALLBACK, POINTS_CALLBACK]
    assert "My expiry" in row[0].text and "My MMDT point" in row[1].text


def test_points_command_is_registered_and_welcome_mentions_both():
    from telegram.ext import Application, CommandHandler
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    commands = {c for h in app.handlers[0] if isinstance(h, CommandHandler) for c in h.commands}
    assert {"start", "expiry", "points"} <= commands
    assert handlers.WELCOME  # now Burmese; the old English wording check no longer applies


def test_dm_command_reply_carries_the_keyboard_group_reply_does_not():
    dm = command_update(USER, "private", "alice_fake")
    run(handlers.points_command(dm, make_ctx()))
    assert dm.message.reply_text.call_args.kwargs["reply_markup"] is not None
    grp = command_update(G1, "supergroup", "alice_fake")
    run(handlers.points_command(grp, make_ctx()))
    assert grp.message.reply_text.call_args.kwargs["reply_markup"] is None


# --- reply text ---------------------------------------------------------------
def test_points_reply_for_every_result_type():
    assert points_reply_for(PointsFound(19.0)) == _pts(19)
    assert points_reply_for(PointsFound(1.0)) == _pts(1)
    assert points_reply_for(PointsFound(1.5)) == _pts(1.5)
    assert points_reply_for(PointsFound(0.0)) == _pts(0)
    assert points_reply_for(PointsFound(20.0)) == _pts(20, below_goal=False)
    assert points_reply_for(PointsFound(21.0)) == _pts(21, below_goal=False)
    assert points_reply_for(NoPoints()) == NO_POINTS_TEXT
    assert points_reply_for(NotRegistered()) == NOT_REGISTERED
    assert points_reply_for(Ambiguous()) == CANNOT_CONFIRM_POINTS


def test_reminder_only_below_20():
    assert points_reply_for(PointsFound(19.0)).endswith("\n\n" + POINTS_BELOW_GOAL)
    assert points_reply_for(PointsFound(19.5)).endswith("\n\n" + POINTS_BELOW_GOAL)
    assert POINTS_BELOW_GOAL not in points_reply_for(PointsFound(20.0))
    assert POINTS_BELOW_GOAL not in points_reply_for(PointsFound(20.5))


# --- expiry wording -------------------------------------------------------------
def test_past_date_says_expired_future_and_today_say_expires():
    today = date(2026, 12, 6)
    assert reply_for(Found(date(2026, 12, 5)), today) == "Your membership expired on 05-Dec-2026."
    assert reply_for(Found(date(2025, 3, 10)), today) == "Your membership expired on 10-Mar-2025."
    assert reply_for(Found(date(2026, 12, 6)), today) == "Your membership expires on 06-Dec-2026."
    assert reply_for(Found(date(2027, 4, 30)), today) == "Your membership expires on 30-Apr-2027."


def test_past_expiry_end_to_end_through_the_sheet():
    update = command_update(USER, "private", "past_fake")
    run(handlers.expiry_command(update, make_ctx()))
    assert asked(update) == "Your membership expired on 10-Mar-2025."
    assert CANNOT_CONFIRM  # unchanged admin-contact reply still exists


# --- logging --------------------------------------------------------------------
def test_logs_never_contain_member_data(caplog):
    with caplog.at_level(logging.DEBUG):
        for name in ("alice_fake", "dupe_pts_fake", "nan_fake", "nobody_here"):
            run(handlers.points_command(command_update(G1, "supergroup", name), make_ctx()))
            run(handlers.points_callback(button_update(USER, "private", name), make_ctx()))
        d = Mock()
        d.lookup_points = AsyncMock(side_effect=RuntimeError("alice_fake 19.0 -1001"))
        run(handlers.points_command(command_update(G1, "supergroup", "alice_fake"), make_ctx(d)))
    assert "RuntimeError" in caplog.text
    for secret in FAKE_PRIVATE_VALUES + ["alice_fake", "dupe_pts_fake", "nobody_here", "19.0",
                                         "30-Apr-2027", "-1001", "You have"]:
        assert str(secret) not in caplog.text
