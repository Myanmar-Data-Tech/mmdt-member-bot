"""Sheet-gated access: who may ask is decided by the Sheet, never by Telegram. Fakes only."""
import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Update
from telegram.ext import ApplicationHandlerStop

import handlers
from config import Settings, parse_group_ids
from handlers import NOT_REGISTERED, TRY_LATER, NO_USERNAME
from sheets import MemberDirectory, SheetsClient, SourceUnavailable
from tests.fakes import ALICE_EXPIRY_TEXT, GID, FakeSheetsSession

G1, G2, OTHER = -1001, -1002, -1999
USER = 42
DATE_TEXT = ALICE_EXPIRY_TEXT


class FakeBot:
    """Any membership call is a failure: the bot must never ask Telegram who is in a group."""

    def __init__(self):
        self.left = []

    async def get_chat_member(self, *args, **kwargs):
        raise AssertionError("getChatMember must never be called")

    async def get_chat_administrators(self, *args, **kwargs):
        raise AssertionError("membership lookups must never be made")

    async def leave_chat(self, chat_id):
        self.left.append(chat_id)


def directory():
    return MemberDirectory(SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None))


def make_ctx(bot=None, groups=(G1, G2), dir_=None):
    ctx = Mock()
    ctx.bot = bot or FakeBot()
    ctx.application.bot = ctx.bot
    ctx.application.bot_data = {
        "directory": dir_ or directory(),
        "allowed_groups": frozenset(groups),
    }
    return ctx


def message_update(chat_id, chat_type, username="alice_fake", user_id=USER):
    update = Mock()
    update.effective_chat.id = chat_id
    update.effective_chat.type = chat_type
    update.effective_user.id = user_id
    update.effective_user.username = username
    update.message.chat.type = chat_type
    update.message.reply_text = AsyncMock()
    return update


def run(coro):
    return asyncio.run(coro)


def replied(update):
    return update.message.reply_text.call_args[0][0]


# --- who may ask: the Sheet decides -------------------------------------------------

def test_listed_user_in_registered_group_gets_date_as_reply():
    update = message_update(G1, "supergroup")
    run(handlers.expiry_command(update, make_ctx()))
    assert replied(update) == DATE_TEXT
    assert update.message.reply_text.call_args.kwargs.get("reply_markup") is None


def test_listed_user_in_dm_gets_date():
    update = message_update(USER, "private")
    run(handlers.expiry_command(update, make_ctx()))
    assert replied(update) == DATE_TEXT


def test_unlisted_user_in_registered_group_gets_not_registered():
    update = message_update(G1, "supergroup", username="nobody_here")
    run(handlers.expiry_command(update, make_ctx()))
    assert replied(update) == NOT_REGISTERED


def test_unlisted_user_in_dm_gets_not_registered():
    update = message_update(USER, "private", username="nobody_here")
    run(handlers.expiry_command(update, make_ctx()))
    assert replied(update) == NOT_REGISTERED


@pytest.mark.parametrize("chat_id,chat_type", [(G1, "supergroup"), (USER, "private")])
def test_user_without_username_gets_no_username_without_lookup(chat_id, chat_type):
    d = Mock()
    d.lookup = AsyncMock()
    update = message_update(chat_id, chat_type, username=None)
    run(handlers.expiry_command(update, make_ctx(dir_=d)))
    assert replied(update) == NO_USERNAME
    d.lookup.assert_not_called()


@pytest.mark.parametrize("chat_id,chat_type", [(G1, "supergroup"), (USER, "private")])
def test_sheet_error_gives_try_later(chat_id, chat_type):
    for exc in (SourceUnavailable("x"), RuntimeError("boom")):
        d = Mock()
        d.lookup = AsyncMock(side_effect=exc)
        update = message_update(chat_id, chat_type)
        run(handlers.expiry_command(update, make_ctx(dir_=d)))
        assert replied(update) == TRY_LATER != NOT_REGISTERED


def test_group_button_replies_to_message_never_edits_it():
    update = Mock()
    q = update.callback_query
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id, q.from_user.username = USER, "alice_fake"
    q.message.chat.type, q.message.chat.id = "supergroup", G1
    q.message.reply_text = AsyncMock()
    run(handlers.expiry_callback(update, make_ctx()))
    q.edit_message_text.assert_not_called()
    assert q.message.reply_text.call_args[0][0] == DATE_TEXT


def test_unlisted_user_group_button_gets_not_registered_as_reply():
    update = Mock()
    q = update.callback_query
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id, q.from_user.username = USER, "nobody_here"
    q.message.chat.type, q.message.chat.id = "supergroup", G1
    q.message.reply_text = AsyncMock()
    run(handlers.expiry_callback(update, make_ctx()))
    q.edit_message_text.assert_not_called()
    assert q.message.reply_text.call_args[0][0] == NOT_REGISTERED


# --- group /start buttons are locked to the member who sent /start -----------------
# Idea and first tests from PR 11 by Phyo-Myat-Oo, re-applied on the current handlers.
def group_button_update(chat_id, chat_type, clicker_id, requester_id, username="alice_fake"):
    """A button tap on a bot reply that answers a /start sent by `requester_id`."""
    update = Mock()
    q = update.callback_query
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id, q.from_user.username = clicker_id, username
    q.message.chat.type, q.message.chat.id = chat_type, chat_id
    q.message.reply_to_message.from_user.id = requester_id
    q.message.reply_text = AsyncMock()
    return update, q


@pytest.mark.parametrize("callback", ["expiry_callback", "points_callback"])
def test_group_button_works_for_the_member_who_sent_start(callback):
    update, q = group_button_update(G1, "supergroup", clicker_id=USER, requester_id=USER)
    run(getattr(handlers, callback)(update, make_ctx()))
    q.answer.assert_awaited_once_with()
    q.message.reply_text.assert_called_once()
    q.edit_message_text.assert_not_called()


@pytest.mark.parametrize("callback,lookup", [("expiry_callback", "lookup"),
                                             ("points_callback", "lookup_points")])
def test_group_button_from_another_member_gets_private_alert_only(callback, lookup):
    d = Mock()
    setattr(d, lookup, AsyncMock())
    update, q = group_button_update(G1, "supergroup", clicker_id=99, requester_id=USER)
    run(getattr(handlers, callback)(update, make_ctx(dir_=d)))
    q.answer.assert_awaited_once_with(handlers.BUTTON_NOT_YOURS, show_alert=True)
    getattr(d, lookup).assert_not_called()
    q.message.reply_text.assert_not_called()
    q.edit_message_text.assert_not_called()


def test_alert_asks_for_start_expiry_or_points():
    for command in ("/start", "/expiry", "/points"):
        assert command in handlers.BUTTON_NOT_YOURS


def test_group_button_lock_works_on_a_deserialized_update():
    parsed = Update.de_json(
        {
            "update_id": 1,
            "callback_query": {
                "id": "1",
                "from": {"id": 99, "is_bot": False, "first_name": "Fake", "username": "bob_fake"},
                "chat_instance": "x",
                "data": handlers.EXPIRY_CALLBACK,
                "message": {
                    "message_id": 2,
                    "date": 1700000001,
                    "chat": {"id": G1, "type": "supergroup"},
                    "reply_to_message": {
                        "message_id": 1,
                        "date": 1700000000,
                        "chat": {"id": G1, "type": "supergroup"},
                        "from": {"id": USER, "is_bot": False, "first_name": "Fake",
                                 "username": "alice_fake"},
                        "text": "/start",
                    },
                },
            },
        },
        bot=None,
    )
    d = Mock()
    d.lookup = AsyncMock()
    update = Mock()
    q = update.callback_query
    q.answer = AsyncMock()
    q.from_user = parsed.callback_query.from_user
    q.message = parsed.callback_query.message
    run(handlers.expiry_callback(update, make_ctx(dir_=d)))
    q.answer.assert_awaited_once_with(handlers.BUTTON_NOT_YOURS, show_alert=True)
    d.lookup.assert_not_called()


@pytest.mark.parametrize("origin", [None, "no_sender", "bad_id"])
def test_group_button_without_a_readable_requester_is_not_locked(origin):
    """No reply_to_message (e.g. /start deleted) must not crash or block; the tapper only
    ever sees their own data."""
    update, q = group_button_update(G1, "supergroup", clicker_id=99, requester_id=USER,
                                    username="alice_fake")
    if origin is None:
        q.message.reply_to_message = None
    elif origin == "no_sender":
        q.message.reply_to_message.from_user = None
    else:
        q.message.reply_to_message.from_user.id = "not-an-int"
    run(handlers.expiry_callback(update, make_ctx()))
    q.answer.assert_awaited_once_with()
    assert q.message.reply_text.call_args[0][0] == DATE_TEXT


@pytest.mark.parametrize("shared_id", [1087968824, 136817688, 777000])
@pytest.mark.parametrize("callback", ["expiry_callback", "points_callback"])
def test_group_button_is_not_locked_when_start_came_from_anonymous_admin_or_channel(
        shared_id, callback):
    """Anonymous admin / channel senders show a shared id; the real person tapping never
    matches it, so these buttons must stay open (the lookup still uses the tapper only)."""
    update, q = group_button_update(G1, "supergroup", clicker_id=USER, requester_id=shared_id)
    run(getattr(handlers, callback)(update, make_ctx()))
    q.answer.assert_awaited_once_with()
    q.message.reply_text.assert_called_once()


def start_update(sender_id, chat_id=G1):
    update = message_update(chat_id, "supergroup", user_id=sender_id)
    update.message.from_user.id = sender_id
    sent = Mock()
    sent.message_id = 555
    update.message.reply_text = AsyncMock(return_value=sent)
    return update


def tap_on_sent_start(clicker_id, reply_to_id):
    """A tap on the bot's /start reply (message 555) whose reply_to_message says reply_to_id."""
    update, q = group_button_update(G1, "supergroup", clicker_id=clicker_id,
                                    requester_id=reply_to_id)
    q.message.message_id = 555
    return update, q


def test_requester_saved_at_send_time_beats_a_misleading_reply_to_message():
    ctx = make_ctx()
    run(handlers.welcome(start_update(USER), ctx))
    # reply_to_message points at somebody else (e.g. another bot's message); saved id wins.
    update, q = tap_on_sent_start(clicker_id=USER, reply_to_id=1234)
    run(handlers.expiry_callback(update, ctx))
    q.answer.assert_awaited_once_with()
    q.message.reply_text.assert_called_once()


def test_saved_requester_still_locks_ordinary_other_members():
    ctx = make_ctx()
    run(handlers.welcome(start_update(USER), ctx))
    update, q = tap_on_sent_start(clicker_id=99, reply_to_id=99)
    run(handlers.expiry_callback(update, ctx))
    q.answer.assert_awaited_once_with(handlers.BUTTON_NOT_YOURS, show_alert=True)
    q.message.reply_text.assert_not_called()


def test_start_from_anonymous_admin_leaves_buttons_unlocked_for_everyone():
    ctx = make_ctx()
    run(handlers.welcome(start_update(1087968824), ctx))
    update, q = tap_on_sent_start(clicker_id=USER, reply_to_id=USER)
    run(handlers.expiry_callback(update, ctx))
    q.answer.assert_awaited_once_with()
    q.message.reply_text.assert_called_once()


def test_saved_requesters_are_bounded(monkeypatch):
    monkeypatch.setattr(handlers, "REQUESTERS_KEPT", 2)
    ctx = make_ctx()
    for n in (1, 2, 3):
        update = start_update(USER)
        update.message.reply_text.return_value.message_id = n
        run(handlers.welcome(update, ctx))
    assert len(ctx.application.bot_data["button_requesters"]) == 2


def test_unregistered_group_button_stays_silent_for_other_member():
    d = Mock()
    d.lookup = AsyncMock()
    update, q = group_button_update(OTHER, "supergroup", clicker_id=99, requester_id=USER)
    run(handlers.expiry_callback(update, make_ctx(dir_=d)))
    q.answer.assert_awaited_once_with()
    d.lookup.assert_not_called()
    q.message.reply_text.assert_not_called()


@pytest.mark.parametrize("callback", ["expiry_callback", "points_callback"])
def test_private_chat_button_is_never_locked(callback):
    update, q = group_button_update(USER, "private", clicker_id=USER, requester_id=99)
    run(getattr(handlers, callback)(update, make_ctx()))
    q.answer.assert_awaited_once_with()
    q.edit_message_text.assert_called_once()
    q.message.reply_text.assert_not_called()


def test_welcome_in_registered_group_and_dm_for_anyone():
    for chat_id, kind in [(G1, "supergroup"), (USER, "private")]:
        update = message_update(chat_id, kind, username="nobody_here")
        run(handlers.welcome(update, make_ctx()))
        assert replied(update) == handlers.WELCOME


# --- other groups ------------------------------------------------------------------

def test_unregistered_group_is_ignored_and_bot_leaves():
    bot = FakeBot()
    ctx = make_ctx(bot)
    update = message_update(OTHER, "supergroup")
    with pytest.raises(ApplicationHandlerStop):
        run(handlers.guard_groups(update, ctx))
    assert bot.left == [OTHER]
    # and the commands themselves stay silent there
    run(handlers.expiry_command(update, ctx))
    run(handlers.welcome(update, ctx))
    update.message.reply_text.assert_not_called()


def test_my_chat_member_update_from_unregistered_group_leaves():
    bot = FakeBot()
    update = Mock()
    update.effective_chat.id, update.effective_chat.type = OTHER, "group"
    update.message = None
    with pytest.raises(ApplicationHandlerStop):
        run(handlers.guard_groups(update, make_ctx(bot)))
    assert bot.left == [OTHER]


def test_guard_lets_registered_groups_and_private_chats_through():
    bot = FakeBot()
    for chat_id, kind in [(G1, "supergroup"), (G2, "group"), (USER, "private")]:
        update = Mock()
        update.effective_chat.id, update.effective_chat.type = chat_id, kind
        run(handlers.guard_groups(update, make_ctx(bot)))
    assert bot.left == []


def test_leave_failure_still_stops_processing(caplog):
    bot = FakeBot()
    bot.leave_chat = AsyncMock(side_effect=RuntimeError("secret detail -1999"))
    update = message_update(OTHER, "group")
    with caplog.at_level(logging.INFO), pytest.raises(ApplicationHandlerStop):
        run(handlers.guard_groups(update, make_ctx(bot)))
    assert "RuntimeError" in caplog.text and "-1999" not in caplog.text


# --- no Telegram membership call anywhere --------------------------------------------

def test_no_get_chat_member_call_on_any_path():
    """The fake bot raises if getChatMember is touched; every path must stay clean."""
    bot = FakeBot()
    ctx = make_ctx(bot)
    for chat_id, kind, name in [(G1, "supergroup", "alice_fake"), (G1, "supergroup", "nobody"),
                                (USER, "private", "alice_fake"), (USER, "private", None),
                                (OTHER, "supergroup", "alice_fake")]:
        for fn in (handlers.expiry_command, handlers.welcome):
            update = message_update(chat_id, kind, username=name)
            run(fn(update, ctx))
    assert bot.left == []


def test_no_membership_module_or_message_remains():
    import importlib.util
    assert importlib.util.find_spec("membership") is None
    assert not hasattr(handlers, "NOT_MEMBER")


def test_logs_contain_no_usernames_or_ids(caplog):
    d = Mock()
    d.lookup = AsyncMock(side_effect=RuntimeError("alice_fake 42 -1001"))
    with caplog.at_level(logging.DEBUG):
        run(handlers.expiry_command(message_update(G1, "supergroup"), make_ctx(dir_=d)))
        run(handlers.expiry_command(message_update(USER, "private"), make_ctx()))
    assert "RuntimeError" in caplog.text
    assert "expiry_lookup unavailable" in caplog.text
    assert "expiry_lookup answered" in caplog.text
    for secret in ("alice_fake", "-1001", "30-Apr-2027"):
        assert secret not in caplog.text


def test_source_unavailable_logs_warning_not_answered(caplog):
    d = Mock()
    d.lookup = AsyncMock(side_effect=SourceUnavailable("x"))
    with caplog.at_level(logging.INFO):
        run(handlers.expiry_command(message_update(USER, "private"), make_ctx(dir_=d)))
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "expiry_lookup unavailable")
    ]


# --- config ------------------------------------------------------------------------

def test_parse_group_ids_accepts_ints_and_spaces():
    assert parse_group_ids("-1001, -1002") == (-1001, -1002)
    assert parse_group_ids("-1001") == (-1001,)


@pytest.mark.parametrize("bad", ["", " ", "-1001,", ",-1001", "-1001,,-1002", "abc", "-1001,x",
                                 "1.5", "-1001,-1001"])
def test_parse_group_ids_rejects_bad_values_without_echoing_them(bad):
    with pytest.raises(RuntimeError) as err:
        parse_group_ids(bad)
    assert bad.strip() not in str(err.value) or not bad.strip()


def test_from_env_requires_and_parses_allowed_group_ids(monkeypatch):
    env = {"TELEGRAM_BOT_TOKEN": "1:fake", "TELEGRAM_WEBHOOK_SECRET": "x" * 20,
           "SHEET_ID": "S", "SHEET_GID": "1"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ALLOWED_GROUP_IDS", raising=False)
    with pytest.raises(RuntimeError, match="ALLOWED_GROUP_IDS"):
        Settings.from_env()
    monkeypatch.setenv("ALLOWED_GROUP_IDS", "-1001,-1002")
    assert Settings.from_env().allowed_group_ids == (-1001, -1002)
    monkeypatch.setenv("ALLOWED_GROUP_IDS", "-1001,oops")
    with pytest.raises(RuntimeError):
        Settings.from_env()


def test_webhook_allows_my_chat_member_updates():
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "set_webhook.py"
    spec = importlib.util.spec_from_file_location("set_webhook", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "my_chat_member" in mod.ALLOWED_UPDATES
