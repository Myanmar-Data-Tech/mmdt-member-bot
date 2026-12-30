import asyncio
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Chat, InaccessibleMessage, Update

import handlers
from handlers import (CANNOT_CONFIRM, EXPIRY_CALLBACK, NO_USERNAME, NOT_REGISTERED, TRY_LATER,
                      USERNAME_CHANGE_BUTTON_TEXT, USERNAME_GUIDE_BUTTON_TEXT, expiry_callback,
                      reply_for)
from sheets import (Ambiguous, Found, MemberDirectory, NoDate, NotRegistered,
                    SheetsClient, SourceUnavailable)
from tests.fakes import ALICE_EXPIRY_TEXT, FAKE_PRIVATE_VALUES, GID, FakeSheetsSession


def make_update(username="alice_fake", data=EXPIRY_CALLBACK, chat_type="private", message=True):
    update, query = Mock(), Mock()
    query.data = data
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.from_user.username = username
    query.from_user.id = 42
    query.message = Mock() if message else None
    if message:
        query.message.chat.type = chat_type
        query.message.chat.id = 1 if chat_type == "private" else GROUP
        query.message.reply_text = AsyncMock()
    update.callback_query = query
    return update, query


GROUP = -1001


def make_context(
    directory,
    username_change_url="",
    username_guide_url="",
):
    ctx = Mock()
    ctx.application.bot_data = {
        "directory": directory,
        "allowed_groups": frozenset({GROUP}),
        "username_change_url": username_change_url,
        "username_guide_url": username_guide_url,
    }
    return ctx


def fake_directory():
    client = SheetsClient(FakeSheetsSession(), "S", GID, sleep=lambda s: None)
    return MemberDirectory(client)


def run(
    update,
    directory,
    username_change_url="",
    username_guide_url="",
):
    asyncio.run(
        expiry_callback(
            update,
            make_context(directory, username_change_url, username_guide_url),
        )
    )


def sent_text(query):
    return query.edit_message_text.call_args[0][0]


def sent_markup(query, private=True):
    call = query.edit_message_text.call_args if private else query.message.reply_text.call_args
    return call.kwargs["reply_markup"]


def test_reply_contains_only_the_date():
    update, query = make_update()
    run(update, fake_directory())
    assert sent_text(query) == ALICE_EXPIRY_TEXT


    text = sent_text(query)
    for private in FAKE_PRIVATE_VALUES + ["alice_fake", "active", "2026_04", "01-Nov-2025"]:
        assert private not in text


def test_not_registered_reply_text():
    update, query = make_update(username="nobody_here")
    run(update, fake_directory())
    assert sent_text(query) == NOT_REGISTERED


def test_user_without_telegram_username_gets_not_registered():
    update, query = make_update(username=None)
    directory = Mock()
    run(update, directory)
    assert sent_text(query) == NO_USERNAME
    directory.lookup.assert_not_called()


def test_sheet_problem_says_try_later_not_not_registered():
    directory = Mock()
    directory.lookup = AsyncMock(side_effect=SourceUnavailable("x"))
    update, query = make_update()
    run(update, directory)
    assert sent_text(query) == TRY_LATER != NOT_REGISTERED
    directory.lookup = AsyncMock(side_effect=RuntimeError("boom"))
    update, query = make_update()
    run(update, directory)
    assert sent_text(query) == TRY_LATER


def test_duplicate_and_blank_date_reply_admin_contact_without_data():
    update, query = make_update(username="dupe_fake")
    run(update, fake_directory())
    assert sent_text(query) == CANNOT_CONFIRM
    assert "2027" not in sent_text(query)
    update, query = make_update(username="carol_fake")
    run(update, fake_directory())
    assert sent_text(query) == CANNOT_CONFIRM


def test_reply_for_every_result_type():
    assert "01-Oct-2026" in reply_for(Found(date(2026, 10, 1)))
    assert reply_for(NotRegistered()) == NOT_REGISTERED
    assert reply_for(NoDate()) == reply_for(Ambiguous()) == CANNOT_CONFIRM


def test_callback_data_can_never_select_another_users_data():
    """The lookup key is the sender's username, whatever the callback data says."""
    directory = Mock()
    directory.lookup = AsyncMock(return_value=NotRegistered())
    for hostile in ["expiry_bob_fake", "renew_6month_bob_fake", "expiry:bob_fake", "bob_fake"]:
        update, _ = make_update(username="alice_fake", data=hostile)
        run(update, directory)
    assert [c.args[0] for c in directory.lookup.call_args_list] == ["alice_fake"] * 4


def test_only_the_exact_constant_callback_is_routed():
    from telegram.ext import Application, CallbackQueryHandler
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    cb = [h for h in app.handlers[0] if isinstance(h, CallbackQueryHandler)]
    assert len(cb) == 2
    by_callback = {h.callback.__name__: h.pattern for h in cb}
    for name, constant in (("expiry_callback", EXPIRY_CALLBACK),
                           ("points_callback", handlers.POINTS_CALLBACK)):
        pat = by_callback[name]
        assert pat.match(constant)
        for hostile in [constant + "_bob", "renew_yes_bob", "menu_subscription", "x" + constant,
                        constant + " ", constant + ":bob_fake"]:
            assert not pat.match(hostile)
    assert not by_callback["expiry_callback"].match(handlers.POINTS_CALLBACK)
    assert not by_callback["points_callback"].match(EXPIRY_CALLBACK)


def test_unregistered_group_button_is_silent_and_no_lookup_happens():
    directory = Mock()
    update, query = make_update(chat_type="supergroup")
    query.message.chat.id = -999
    run(update, directory)
    directory.lookup.assert_not_called()
    query.edit_message_text.assert_not_called()
    query.message.reply_text.assert_not_called()


def test_inaccessible_message_is_refused():
    directory = Mock()
    update, query = make_update(message=False)
    run(update, directory)
    directory.lookup.assert_not_called()
    query.edit_message_text.assert_not_called()


@pytest.mark.parametrize("chat_type,chat_id", [("private", 1), ("supergroup", GROUP)])
def test_inaccessible_message_object_is_refused(chat_type, chat_id):
    directory = Mock()
    update, query = make_update(chat_type=chat_type)
    query.message = InaccessibleMessage(Chat(chat_id, chat_type), message_id=1)
    run(update, directory)
    query.answer.assert_awaited_once()
    directory.lookup.assert_not_called()
    query.edit_message_text.assert_not_called()


@pytest.mark.parametrize("chat_type,chat_id", [("private", 1), ("supergroup", GROUP)])
def test_zero_date_deserialized_callback_message_is_refused(chat_type, chat_id):
    parsed = Update.de_json(
        {
            "update_id": 1,
            "callback_query": {
                "id": "1",
                "from": {"id": 42, "is_bot": False, "first_name": "Fake", "username": "alice_fake"},
                "chat_instance": "x",
                "data": EXPIRY_CALLBACK,
                "message": {"message_id": 1, "date": 0, "chat": {"id": chat_id, "type": chat_type}},
            },
        },
        bot=None,
    )
    assert parsed.callback_query.message.is_accessible is False
    directory = Mock()
    update, query = make_update(chat_type=chat_type)
    query.message = parsed.callback_query.message
    run(update, directory)
    query.answer.assert_awaited_once()
    directory.lookup.assert_not_called()
    query.edit_message_text.assert_not_called()


def test_welcome_ignored_in_unregistered_group_but_sent_in_private():
    update = Mock()
    update.effective_chat.type = "group"
    update.effective_chat.id = -999
    update.message.reply_text = AsyncMock()
    ctx = make_context(Mock())
    asyncio.run(handlers.welcome(update, ctx))
    update.message.reply_text.assert_not_called()
    update.effective_chat.type = "private"
    asyncio.run(handlers.welcome(update, ctx))
    update.message.reply_text.assert_awaited_once()


def test_slash_date_and_numeric_cells_end_to_end():
    update, query = make_update(username="slash_fake")
    run(update, fake_directory())
    assert sent_text(query) == CANNOT_CONFIRM            # ambiguous 10/11/2026 is not guessed
    update, query = make_update(username="serial_fake")
    run(update, fake_directory())
    assert sent_text(query) == ALICE_EXPIRY_TEXT

def test_not_registered_shows_username_change_button_when_configured():
    form_url = "https://docs.google.com/forms/d/e/test-form/viewform"
    update, query = make_update(username="nobody_here")
    run(update, fake_directory(), username_change_url=form_url)
    assert sent_text(query) == NOT_REGISTERED
    button = sent_markup(query).inline_keyboard[0][0]
    assert button.text == USERNAME_CHANGE_BUTTON_TEXT
    assert button.url == form_url
    assert button.callback_data is None


def test_not_registered_without_url_keeps_default_keyboard():
    update, query = make_update(username="nobody_here")
    run(update, fake_directory(), username_change_url="")
    assert sent_text(query) == NOT_REGISTERED
    assert sent_markup(query) == handlers.keyboard()


def test_not_registered_in_registered_group_shows_username_change_button():
    form_url = "https://docs.google.com/forms/d/e/test-form/viewform"
    update, query = make_update(username="nobody_here", chat_type="supergroup")
    run(update, fake_directory(), username_change_url=form_url)
    assert query.message.reply_text.call_args[0][0] == NOT_REGISTERED
    button = sent_markup(query, private=False).inline_keyboard[0][0]
    assert button.text == USERNAME_CHANGE_BUTTON_TEXT
    assert button.url == form_url


def test_missing_username_without_guide_url_keeps_default_keyboard_and_never_shows_form():
    form_url = "https://docs.google.com/forms/d/e/test-form/viewform"
    update, query = make_update(username=None)
    directory = Mock()
    run(update, directory, username_change_url=form_url, username_guide_url="")
    assert sent_text(query) == NO_USERNAME
    directory.lookup.assert_not_called()
    assert sent_markup(query) == handlers.keyboard()


def test_missing_username_shows_configured_guide_button_not_form_button():
    form_url = "https://docs.google.com/forms/d/e/test-form/viewform"
    custom_guide = "https://guide.example.test/telegram"
    update, query = make_update(username=None)
    directory = Mock()
    run(update, directory, username_change_url=form_url, username_guide_url=custom_guide)
    assert sent_text(query) == NO_USERNAME
    directory.lookup.assert_not_called()
    button = sent_markup(query).inline_keyboard[0][0]
    assert button.text == USERNAME_GUIDE_BUTTON_TEXT
    assert button.url == custom_guide
    assert button.url != form_url
    assert button.callback_data is None
