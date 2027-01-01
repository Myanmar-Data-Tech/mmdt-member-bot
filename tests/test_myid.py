"""/myid: the sender's own Telegram ID, in a direct message only. Fakes only."""
import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.constants import ParseMode

import handlers
from sheets import SHARED_SENDER_IDS

GROUP, OTHER, USER = -1001, -1999, 42
FORM = "https://example.com/profile"


def ask(chat_type, chat_id, user_id=USER, form_url=""):
    update, ctx = Mock(), Mock()
    ctx.bot.username = "fake_mmdt_bot"
    ctx.application.bot_data = {"directory": Mock(), "allowed_groups": frozenset({GROUP}),
                                "profile_lookup_url": form_url}
    update.effective_chat.type, update.effective_chat.id = chat_type, chat_id
    update.effective_user.id = user_id
    update.message.reply_text = AsyncMock()
    asyncio.run(handlers.myid_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []  # never reads the Sheet
    return update.message.reply_text


def test_direct_message_shows_the_senders_own_id_and_logs_nothing(caplog):
    caplog.set_level(logging.DEBUG)
    ask("private", USER).assert_awaited_once_with(
        "🆔 သင့်ရဲ့ Telegram ID: <code>42</code>", parse_mode=ParseMode.HTML, reply_markup=None)
    assert not [r for r in caplog.records if r.name.startswith("mmdt_bot")]


def test_direct_message_has_the_profile_form_button_without_the_id_in_the_link():
    markup = ask("private", USER, form_url=FORM).await_args.kwargs["reply_markup"]
    assert [[(b.text, b.url) for b in row] for row in markup.inline_keyboard] == [
        [(handlers.PROFILE_LOOKUP_LABEL, FORM)]]


def test_button_is_hidden_when_the_link_is_not_valid():
    assert ask("private", USER, form_url="http://x").await_args.kwargs["reply_markup"] is None


@pytest.mark.parametrize("user_id", [USER, *sorted(SHARED_SENDER_IDS)])
def test_group_members_and_anonymous_admins_are_sent_to_a_direct_message(user_id):
    reply = ask("supergroup", GROUP, user_id, form_url=FORM)
    reply.assert_awaited_once_with(handlers.MY_ID_IN_PRIVATE.format("fake_mmdt_bot"))
    text = reply.await_args.args[0]
    assert "@fake_mmdt_bot " in text and "/myid" in text and str(user_id) not in text


@pytest.mark.parametrize("chat_type", ["supergroup", "channel"])
def test_unregistered_chat_gets_no_answer(chat_type):
    ask(chat_type, OTHER).assert_not_called()
