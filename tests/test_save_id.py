"""Telegram ID check and the "Save my Telegram ID" email. Fakes only."""
import asyncio
import logging
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest

import handlers
import mail_client
from sheets import Found, HeaderError, MemberDirectory, NotRegistered, PointsFound, SheetsClient
from tests.fakes import GID, HEADER, ROWS, FakeSheetsSession

GROUP, OWNER, STRANGER = -1001, 42, 99
CHATS = [("private", OWNER), ("supergroup", GROUP)]
FOUND = Found(date(2027, 4, 30))


def make_directory(alice_id="", header=("tele_id",)):
    rows = [row + [alice_id if row[4] == "alice_fake" else ""] for row in ROWS]
    session = FakeSheetsSession(header=HEADER + list(header), rows=rows)
    return MemberDirectory(SheetsClient(session, "S", GID, sleep=lambda s: None))


@pytest.fixture
def sent(monkeypatch):
    mails = []
    monkeypatch.setattr(mail_client, "configured", lambda: True)
    monkeypatch.setattr(mail_client, "send", lambda *mail: mails.append(mail))
    return mails


def make_ctx(directory):
    ctx = Mock()
    ctx.application.bot_data = {"directory": directory, "allowed_groups": frozenset({GROUP})}
    return ctx


def ask_expiry(ctx, chat_type="private", chat_id=OWNER, username="alice_fake"):
    """Send /expiry and return the callback data of the reply's buttons."""
    update = Mock()
    update.effective_chat.type, update.effective_chat.id = chat_type, chat_id
    update.effective_user.id, update.effective_user.username = OWNER, username
    update.message.reply_text = AsyncMock()
    asyncio.run(handlers.expiry_command(update, ctx))
    markup = update.message.reply_text.call_args.kwargs["reply_markup"]
    return [b.callback_data for row in markup.inline_keyboard for b in row] if markup else []


def tap_save(ctx, chat_type="private", chat_id=OWNER, user_id=OWNER, username="alice_fake"):
    update = Mock()
    query = update.callback_query
    query.answer = AsyncMock()
    query.from_user.id, query.from_user.username = user_id, username
    query.message.chat.type, query.message.chat.id = chat_type, chat_id
    query.message.reply_text = AsyncMock()
    asyncio.run(handlers.save_id_callback(update, ctx))
    query.answer.assert_awaited_once_with()
    return [call.args[0] for call in query.message.reply_text.call_args_list]


# --- checking the ID ----------------------------------------------------------

@pytest.mark.parametrize("cell", [OWNER, float(OWNER), f" {OWNER} "])
def test_saved_id_is_checked_instead_of_the_username(cell):
    d = make_directory(cell)
    assert asyncio.run(d.lookup("renamed_fake", OWNER)) == FOUND
    assert asyncio.run(d.lookup(None, OWNER)) == FOUND
    assert asyncio.run(d.lookup_points(None, OWNER)) == PointsFound(19.0)
    assert asyncio.run(d.lookup("alice_fake", STRANGER)) == NotRegistered()


@pytest.mark.parametrize("cell", ["", "not an id", -1001])
def test_username_is_used_while_no_valid_id_is_saved(cell):
    assert asyncio.run(make_directory(cell).lookup("alice_fake", OWNER)) == FOUND


def test_duplicated_id_column_is_refused():
    with pytest.raises(HeaderError):
        asyncio.run(make_directory(header=("tele_id", "tele_id")).lookup("alice_fake", OWNER))


# --- the save button ----------------------------------------------------------

@pytest.mark.parametrize("chat_type,chat_id", CHATS)
def test_member_without_a_saved_id_can_email_it_once(sent, chat_type, chat_id):
    ctx = make_ctx(make_directory())
    assert handlers.SAVE_ID_CALLBACK in ask_expiry(ctx, chat_type, chat_id)
    for _ in range(2):
        assert tap_save(ctx, chat_type, chat_id) == [handlers.SAVE_ID_SENT]
    assert len(sent) == 1
    assert "Username: @alice_fake\nTelegram ID: 42\n" in sent[0][1]


@pytest.mark.parametrize("alice_id,username", [(OWNER, "alice_fake"), (STRANGER, "alice_fake"),
                                               ("", "nobody_here"), ("", None)])
def test_no_button_and_no_email_when_there_is_nothing_to_save(sent, alice_id, username):
    ctx = make_ctx(make_directory(alice_id))
    assert handlers.SAVE_ID_CALLBACK not in ask_expiry(ctx, username=username)
    assert tap_save(ctx, username=username) == [handlers.SAVE_ID_REFUSED]
    assert sent == []


def test_no_button_when_email_is_not_configured(monkeypatch):
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert handlers.SAVE_ID_CALLBACK not in ask_expiry(make_ctx(make_directory()))


def test_unregistered_group_is_ignored(sent):
    assert tap_save(make_ctx(make_directory()), "supergroup", -1999) == []
    assert sent == []


def test_failed_email_can_be_retried_and_logs_no_member_data(sent, monkeypatch, caplog):
    ctx = make_ctx(make_directory())
    with monkeypatch.context() as broken, caplog.at_level(logging.DEBUG):
        broken.setattr(mail_client, "send", Mock(side_effect=OSError("alice_fake 42")))
        assert tap_save(ctx) == [handlers.TRY_LATER]
    assert "alice_fake" not in caplog.text and "42" not in caplog.text
    assert tap_save(ctx) == [handlers.SAVE_ID_SENT]
    assert len(sent) == 1


def test_mail_goes_to_the_admin_over_an_encrypted_connection(monkeypatch):
    for name, value in (("SMTP_USER", "bot@example.invalid"), ("SMTP_PASSWORD", "fake"),
                        ("REPORT_EMAIL", "admin@example.invalid")):
        monkeypatch.setenv(name, value)
    smtp = Mock()
    smtp.return_value.__enter__ = Mock(return_value=smtp)
    smtp.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(mail_client.smtplib, "SMTP_SSL", smtp)
    assert mail_client.configured()
    mail_client.send("Subject", "Body")
    smtp.login.assert_called_once_with("bot@example.invalid", "fake")
    assert smtp.send_message.call_args[0][0]["To"] == "admin@example.invalid"
