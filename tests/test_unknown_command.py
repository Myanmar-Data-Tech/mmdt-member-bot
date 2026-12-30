"""An unknown command gets the guide in a direct message and silence in groups. Fakes only."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Update
from telegram.ext import Application

import handlers
from handlers import HELP, UNKNOWN_COMMAND

GROUP, OTHER = -1001, -1999
BOT = SimpleNamespace(username="fake_mmdt_bot", defaults=None)


def chosen_handler(text, chat_type="private", chat_id=1):
    """The callback the real registration picks for a message, or None for silence."""
    word = text.split()[0]
    entities = [{"type": "bot_command", "offset": 0, "length": len(word)}]
    update = Update.de_json({
        "update_id": 1,
        "message": {
            "message_id": 1, "date": 0, "text": text,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": 42, "is_bot": False, "first_name": "Fake"},
            "entities": entities if text.startswith("/") else [],
        },
    }, BOT)
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    for handler in app.handlers[0]:
        if handler.check_update(update) not in (None, False):
            return handler.callback
    return None


def ask(chat_type="private", chat_id=1, text="/point"):
    ctx, update = Mock(), Mock()
    # A bare Mock directory: any lookup would show up in `method_calls`.
    ctx.application.bot_data = {"directory": Mock(), "allowed_groups": frozenset({GROUP})}
    update.effective_chat.type, update.effective_chat.id = chat_type, chat_id
    update.message.text = text
    update.message.reply_text = AsyncMock()
    asyncio.run(handlers.unknown_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []  # never reads the Sheet
    return update.message.reply_text


@pytest.mark.parametrize("text", ["/point", "/expire", "/EXPIRYY", "/foo bar", "/points_now"])
def test_unknown_command_in_a_direct_message_is_answered(text):
    assert chosen_handler(text) is handlers.unknown_command


@pytest.mark.parametrize("text,callback", [
    ("/start", handlers.welcome),
    ("/start from_link", handlers.welcome),
    ("/help", handlers.help_command),
    ("/expiry", handlers.expiry_command),
    ("/points", handlers.points_command),
    ("/POINTS", handlers.points_command),
    ("/points@fake_mmdt_bot", handlers.points_command),
    ("hello", handlers.welcome),
])
def test_known_commands_and_plain_text_work_as_before(text, callback):
    assert chosen_handler(text) is callback


@pytest.mark.parametrize("chat_type", ["group", "supergroup"])
@pytest.mark.parametrize("text", ["/point", "/ban", "/points@another_bot"])
def test_groups_stay_silent(chat_type, text):
    assert chosen_handler(text, chat_type, GROUP) is None


def test_reply_is_the_guide_with_buttons_and_does_not_repeat_the_input():
    reply = ask(text="/secret_typo")
    reply.assert_awaited_once_with(f"{UNKNOWN_COMMAND}\n\n{HELP}",
                                   reply_markup=handlers.keyboard())
    assert "secret_typo" not in reply.call_args[0][0]


@pytest.mark.parametrize("chat_id", [GROUP, OTHER])
def test_handler_itself_never_answers_in_a_group(chat_id):
    ask("supergroup", chat_id).assert_not_called()


def test_update_without_a_message_is_ignored():
    asyncio.run(handlers.unknown_command(Mock(message=None), Mock()))
