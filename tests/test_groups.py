"""Group-members feature: membership check, group/DM behaviour, config. Fakes only."""
import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import ApplicationHandlerStop

import handlers
from config import Settings, parse_group_ids
from handlers import NOT_MEMBER
from membership import NO_TTL, YES_TTL, GroupMembership
from sheets import MemberDirectory, SheetsClient
from tests.fakes import GID, FakeSheetsSession

G1, G2, OTHER = -1001, -1002, -1999
USER = 42


class FakeBot:
    def __init__(self, members=None, fail=None):
        self.members = members or {}  # (group, user) -> ChatMember-like
        self.fail = fail
        self.calls = 0
        self.left = []

    async def get_chat_member(self, group, user):
        self.calls += 1
        if self.fail:
            raise self.fail
        if (group, user) not in self.members:
            raise RuntimeError("not found")  # like Telegram for unknown users
        return self.members[(group, user)]

    async def leave_chat(self, chat_id):
        self.left.append(chat_id)


def cm(status, is_member=None):
    return SimpleNamespace(status=status, is_member=is_member)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def directory():
    return MemberDirectory(SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None))


def make_ctx(bot, clock=None, groups=(G1, G2)):
    ctx = Mock()
    ctx.bot = bot
    ctx.application.bot_data = {
        "directory": directory(),
        "membership": GroupMembership(bot, groups, clock or Clock()),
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


# --- member answered ---------------------------------------------------------------

def test_member_in_registered_group_gets_date_as_reply():
    update = message_update(G1, "supergroup")
    ctx = make_ctx(FakeBot({(G1, USER): cm("member")}))
    run(handlers.expiry_command(update, ctx))
    assert replied(update) == "Your membership expires on 30-Apr-2027."
    assert update.message.reply_text.call_args.kwargs.get("reply_markup") is None


def test_member_in_dm_gets_date():
    update = message_update(USER, "private")
    ctx = make_ctx(FakeBot({(G1, USER): cm("administrator")}))
    run(handlers.expiry_command(update, ctx))
    assert replied(update) == "Your membership expires on 30-Apr-2027."


def test_creator_and_restricted_member_count_restricted_non_member_does_not():
    for status, flag, expected in [("creator", None, True), ("restricted", True, True),
                                   ("restricted", False, False), ("left", None, False),
                                   ("kicked", None, False)]:
        ms = GroupMembership(FakeBot({(G1, USER): cm(status, flag)}), [G1], Clock())
        assert run(ms.is_member(USER)) is expected


def test_group_button_replies_to_message_never_edits_it():
    update = Mock()
    q = update.callback_query
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id, q.from_user.username = USER, "alice_fake"
    q.message.chat.type, q.message.chat.id = "supergroup", G1
    q.message.reply_text = AsyncMock()
    run(handlers.expiry_callback(update, make_ctx(FakeBot({(G1, USER): cm("member")}))))
    q.edit_message_text.assert_not_called()
    assert q.message.reply_text.call_args[0][0] == "Your membership expires on 30-Apr-2027."


# --- non-members ------------------------------------------------------------------

def test_non_member_in_dm_is_told_members_only_and_no_lookup():
    update = message_update(USER, "private")
    ctx = make_ctx(FakeBot())
    ctx.application.bot_data["directory"] = Mock()
    run(handlers.expiry_command(update, ctx))
    assert replied(update) == "This bot is for MMDT group members only." == NOT_MEMBER
    ctx.application.bot_data["directory"].lookup.assert_not_called()


def test_non_member_dm_text_and_start_also_refused():
    for fn in (handlers.welcome, handlers.expiry_command):
        update = message_update(USER, "private")
        run(fn(update, make_ctx(FakeBot())))
        assert replied(update) == NOT_MEMBER


def test_non_member_in_registered_group_is_ignored_silently():
    update = message_update(G1, "supergroup")
    run(handlers.expiry_command(update, make_ctx(FakeBot())))
    update.message.reply_text.assert_not_called()
    update = message_update(G1, "supergroup")
    run(handlers.welcome(update, make_ctx(FakeBot())))
    update.message.reply_text.assert_not_called()


# --- other groups ------------------------------------------------------------------

def test_unregistered_group_is_ignored_and_bot_leaves():
    bot = FakeBot({(G1, USER): cm("member")})
    ctx = make_ctx(bot)
    update = message_update(OTHER, "supergroup")
    with pytest.raises(ApplicationHandlerStop):
        run(handlers.guard_groups(update, ctx))
    assert bot.left == [OTHER]
    assert bot.calls == 0  # no membership lookups for an unregistered group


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


# --- cache -------------------------------------------------------------------------

def test_user_who_left_is_refused_after_cache_expiry():
    bot = FakeBot({(G1, USER): cm("member")})
    clock = Clock()
    ms = GroupMembership(bot, [G1], clock)
    assert run(ms.is_member(USER)) is True
    del bot.members[(G1, USER)]
    clock.now += YES_TTL - 1
    assert run(ms.is_member(USER)) is True  # still cached
    assert bot.calls == 1
    clock.now += 2
    assert run(ms.is_member(USER)) is False  # Telegram asked again


def test_no_answer_is_cached_only_30_seconds():
    bot = FakeBot({(G1, USER): cm("left")})
    clock = Clock()
    ms = GroupMembership(bot, [G1], clock)
    assert run(ms.is_member(USER)) is False
    bot.members[(G1, USER)] = cm("member")
    clock.now += NO_TTL - 1
    assert run(ms.is_member(USER)) is False
    clock.now += 2
    assert run(ms.is_member(USER)) is True


# --- errors ------------------------------------------------------------------------

def test_telegram_error_fails_closed_and_logs_class_only(caplog):
    bot = FakeBot(fail=ConnectionError("https://api.telegram.org/bot123:TOKEN/x -1001 alice_fake"))
    ms = GroupMembership(bot, [G1], Clock())
    with caplog.at_level(logging.INFO):
        assert run(ms.is_member(USER)) is False
    assert "ConnectionError" in caplog.text
    for secret in ("TOKEN", "-1001", "alice_fake", str(USER)):
        assert secret not in caplog.text
    bot.fail = None
    bot.members[(G1, USER)] = cm("member")
    assert run(ms.is_member(USER)) is True  # errors are not cached


def test_error_in_dm_gives_members_only_message_not_a_date():
    update = message_update(USER, "private")
    run(handlers.expiry_command(update, make_ctx(FakeBot(fail=TimeoutError()))))
    assert replied(update) == NOT_MEMBER


# --- multiple groups ---------------------------------------------------------------

def test_member_of_second_group_only_is_accepted():
    bot = FakeBot({(G2, USER): cm("member")})
    assert run(GroupMembership(bot, [G1, G2], Clock()).is_member(USER)) is True
    update = message_update(G1, "supergroup")
    run(handlers.expiry_command(update, make_ctx(FakeBot({(G2, USER): cm("member")}))))
    assert replied(update) == "Your membership expires on 30-Apr-2027."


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
