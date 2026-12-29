"""/help: a fixed guide that never reads the Sheet. Fakes only."""
import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import Application, CommandHandler

import handlers
from handlers import HELP

GROUP, OTHER = -1001, -1999


def make_context():
    ctx = Mock()
    # A bare Mock directory: any lookup would show up in `method_calls`.
    ctx.application.bot_data = {"directory": Mock(), "allowed_groups": frozenset({GROUP})}
    return ctx


def make_update(chat_type="private", chat_id=1, username="alice_fake"):
    update = Mock()
    update.effective_chat.type = chat_type
    update.effective_chat.id = chat_id
    update.effective_user.username = username
    update.message.reply_text = AsyncMock()
    return update


def ask(update):
    ctx = make_context()
    asyncio.run(handlers.help_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []  # never reads the Sheet
    return update.message.reply_text


def test_private_help_has_the_guide_and_buttons():
    reply = ask(make_update())
    reply.assert_awaited_once_with(HELP, reply_markup=handlers.keyboard())


@pytest.mark.parametrize("chat_type", ["group", "supergroup"])
def test_registered_group_help_has_no_buttons(chat_type):
    reply = ask(make_update(chat_type, GROUP))
    reply.assert_awaited_once_with(HELP, reply_markup=None)


@pytest.mark.parametrize("chat_type", ["group", "supergroup", "channel"])
def test_unregistered_chat_gets_no_answer(chat_type):
    ask(make_update(chat_type, OTHER)).assert_not_called()


@pytest.mark.parametrize("username", [None, "nobody_here"])
def test_people_not_in_the_sheet_can_use_help(username):
    ask(make_update(username=username)).assert_awaited_once()


def test_update_without_a_message_is_ignored():
    update = make_update()
    update.message = None
    asyncio.run(handlers.help_command(update, make_context()))


def test_help_is_registered_and_lists_every_command():
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    commands = {c: h.callback for h in app.handlers[0] if isinstance(h, CommandHandler)
                for c in h.commands}
    assert commands["help"] is handlers.help_command
    for command in commands:
        assert f"/{command} " in HELP
