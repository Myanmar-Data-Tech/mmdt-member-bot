"""Telegram ID check and the "Save my Telegram ID" email. Fakes only."""
import asyncio
import html
import json
import logging
import re
import ssl
import threading
from datetime import date
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from telegram.ext import Application
from telegram.request import BaseRequest

import app as app_module
import handlers
import mail_client
from config import Settings
from sheets import Found, HeaderError, MemberDirectory, NotRegistered, PointsFound, SheetsClient
from tests.fakes import GID, HEADER, ROWS, FakeSheetsSession

GROUP, OWNER, STRANGER = -1001, 42, 99
CHATS = [("private", OWNER), ("supergroup", GROUP)]
FOUND = Found(date(2027, 4, 30))


def make_directory(alice_id="", header=("tele_id",), extra=()):
    rows = [row + [alice_id if row[4] == "alice_fake" else ""] for row in ROWS] + list(extra)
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
    ctx.application.bot_data = {"directory": directory, "allowed_groups": frozenset({GROUP}),
                                "save_id_enabled": True}
    return ctx


def ask_expiry(ctx, chat_type="private", chat_id=OWNER, username="alice_fake",
               command=handlers.expiry_command):
    """Send a command and return the callback data of the reply's buttons."""
    update = Mock()
    update.effective_chat.type, update.effective_chat.id = chat_type, chat_id
    update.effective_user.id, update.effective_user.username = OWNER, username
    update.message.from_user.id = OWNER
    update.message.reply_text = AsyncMock(return_value=Mock(message_id=7))
    asyncio.run(command(update, ctx))
    markup = update.message.reply_text.call_args.kwargs["reply_markup"]
    return [b.callback_data for row in markup.inline_keyboard for b in row] if markup else []


def tap_save(ctx, chat_type="private", chat_id=OWNER, user_id=OWNER, username="alice_fake",
             title="Fake\nGroup"):
    update = Mock()
    query = update.callback_query
    query.answer = AsyncMock()
    query.from_user.id, query.from_user.username = user_id, username
    query.from_user.full_name = "Telegram\nName"
    query.message.chat.type, query.message.chat.id = chat_type, chat_id
    query.message.chat.title = title
    query.message.reply_text, query.message.message_id = AsyncMock(), 7
    query.message.reply_to_message = None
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


@pytest.mark.parametrize("cell", ["", "  "])
def test_username_is_used_while_no_id_is_saved(cell):
    assert asyncio.run(make_directory(cell).lookup("alice_fake", OWNER)) == FOUND


@pytest.mark.parametrize("cell", ["not an id", -1001, 0, 42.5, True, "42 99"])
def test_unreadable_id_locks_the_row(sent, cell):
    d = make_directory(cell)
    assert asyncio.run(d.lookup("alice_fake", OWNER)) == NotRegistered()
    assert asyncio.run(d.lookup_points("alice_fake", OWNER)) == NotRegistered()
    assert tap_save(make_ctx(d)) == [handlers.SAVE_ID_REFUSED] and sent == []


@pytest.mark.parametrize("first,second", [(OWNER, ""), ("", OWNER), ("unreadable", "")])
def test_a_saved_id_locks_every_row_with_that_username(first, second):
    d = make_directory(first, extra=[ROWS[0] + [second]])
    assert asyncio.run(d.lookup("alice_fake", STRANGER)) == NotRegistered()
    if OWNER in (first, second):
        assert asyncio.run(d.lookup("alice_fake", OWNER)) == FOUND


def test_duplicated_id_column_is_refused():
    with pytest.raises(HeaderError):
        asyncio.run(make_directory(header=("tele_id", "tele_id")).lookup("alice_fake", OWNER))


# --- the save button ----------------------------------------------------------

@pytest.mark.parametrize("chat_type,chat_id", CHATS)
def test_member_without_a_saved_id_can_email_it_once(sent, chat_type, chat_id):
    ctx = make_ctx(make_directory())
    assert handlers.SAVE_ID_CALLBACK in ask_expiry(ctx, chat_type, chat_id)
    assert tap_save(ctx, chat_type, chat_id) == [handlers.SAVE_ID_SENT]
    assert tap_save(ctx, chat_type, chat_id) == [handlers.SAVE_ID_PENDING]
    assert len(sent) == 1
    subject, text, _page = sent[0]
    place = "Private chat" if chat_type == "private" else "Group: Fake Group"
    assert subject == "Save Telegram ID request: @alice_fake"
    assert text.startswith("Save Telegram ID request\n\nTelegram ID: 42\nUsername: @alice_fake\n"
                           f"Telegram name: Telegram Name\nSent from: {place}\nTime: ")
    assert text.endswith(" (Bangkok)")


def test_both_versions_have_the_same_rows_and_unsafe_text_adds_nothing():
    evil = "<b>&\"x\"</b> မောင်\r\nBcc: thief@example.invalid\u2028<img src=x>"
    user = Mock(id=42, username=evil, full_name=evil)
    subject, text, page = mail_client.save_id_request(user, Mock(type="supergroup", title=None))
    assert "\n" not in subject and "\r" not in subject and not re.search("(?m)^Bcc", text)
    assert "<img" not in page and "<b>" not in page
    cells = [html.unescape(c) for c in re.findall(r"<t[hd] [^>]*>(.*?)</t[hd]>", page)]
    assert [f"{label}: {value}" for label, value in zip(cells[::2], cells[1::2])] == text.split("\n")[2:]
    assert "Sent from: Group: (none)" in text


@pytest.mark.parametrize("alice_id,username", [(OWNER, "alice_fake"), (STRANGER, "alice_fake"),
                                               ("", "nobody_here"), ("", None)])
def test_no_button_and_no_email_when_there_is_nothing_to_save(sent, alice_id, username):
    ctx = make_ctx(make_directory(alice_id))
    assert handlers.SAVE_ID_CALLBACK not in ask_expiry(ctx, username=username)
    assert tap_save(ctx, username=username) == [handlers.SAVE_ID_REFUSED]
    assert sent == []


@pytest.mark.parametrize("chat_type,chat_id", CHATS)
def test_only_an_expiry_date_offers_the_button(sent, chat_type, chat_id):
    ctx = make_ctx(make_directory())
    for command in (handlers.welcome, handlers.help_command, handlers.points_command):
        assert handlers.SAVE_ID_CALLBACK not in ask_expiry(ctx, chat_type, chat_id, command=command)
    for username in ("carol_fake", "dupe_fake"):  # no date, and two rows with different dates
        assert handlers.SAVE_ID_CALLBACK not in ask_expiry(ctx, chat_type, chat_id, username)


def test_no_button_when_email_is_not_configured(monkeypatch):
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    assert handlers.SAVE_ID_CALLBACK not in ask_expiry(make_ctx(make_directory()))


def test_turned_off_hides_the_button_and_stops_an_old_one(sent):
    ctx = make_ctx(make_directory())
    ctx.application.bot_data["save_id_enabled"] = False
    assert handlers.SAVE_ID_CALLBACK not in ask_expiry(ctx)
    assert tap_save(ctx) == [handlers.SAVE_ID_OFF] and sent == []


@pytest.mark.parametrize("value,enabled", [(None, False), ("", False), (" ON ", True), ("off", False)])
def test_the_setting_is_read_from_the_environment(monkeypatch, value, enabled):
    set_required_settings(monkeypatch, value)
    app = Application.builder().token("1:fake").updater(None).build()
    app_module.create_app(application=app, directory=make_directory())
    assert app.bot_data["save_id_enabled"] is enabled


def test_an_unclear_setting_stops_startup(monkeypatch):
    set_required_settings(monkeypatch, "maybe")
    with pytest.raises(RuntimeError, match="SAVE_ID_ENABLED"):
        Settings.from_env()


def set_required_settings(monkeypatch, save_id):
    for name, value in (("TELEGRAM_BOT_TOKEN", "1:fake"), ("TELEGRAM_WEBHOOK_SECRET", "test-secret-0123456789"),
                        ("SHEET_ID", "S"), ("SHEET_GID", "1"), ("ALLOWED_GROUP_IDS", "-1001")):
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("SAVE_ID_ENABLED", raising=False)
    if save_id is not None:
        monkeypatch.setenv("SAVE_ID_ENABLED", save_id)


def tap_in_group(callback, ctx, user_id):
    query = Mock(answer=AsyncMock())
    query.from_user.id, query.from_user.username = user_id, "alice_fake"
    query.message.chat.type, query.message.chat.id = "supergroup", GROUP
    query.message.message_id, query.message.reply_to_message = 7, None
    query.message.reply_text = AsyncMock(return_value=Mock(message_id=8))
    asyncio.run(callback(Mock(callback_query=query), ctx))
    return query


def test_only_the_member_who_asked_can_tap_the_group_button(sent):
    ctx = make_ctx(make_directory())
    ask_expiry(ctx, "supergroup", GROUP)
    query = tap_in_group(handlers.save_id_callback, ctx, STRANGER)
    query.answer.assert_awaited_once_with(handlers.BUTTON_NOT_YOURS, show_alert=True)
    query.message.reply_text.assert_not_called()
    assert sent == []
    assert tap_save(ctx, "supergroup", GROUP) == [handlers.SAVE_ID_SENT]


def test_a_reply_to_the_my_expiry_button_belongs_to_the_member_who_tapped(sent):
    ctx = make_ctx(make_directory())
    tap_in_group(handlers.expiry_callback, ctx, OWNER)
    assert ctx.application.bot_data["button_requesters"][(GROUP, 8)] == OWNER


def test_after_a_restart_a_reply_to_the_bot_itself_is_not_locked():
    message = Mock()
    message.chat.type = "supergroup"
    message.reply_to_message.from_user = Mock(id=1, is_bot=True)
    assert not handlers._is_other_members_button(make_ctx(make_directory()), message, Mock(id=OWNER))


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
    mail_client.send("Subject", "Body", "<p>Body</p>")
    assert smtp.call_args.args == ("smtp.gmail.com", 465)
    tls = smtp.call_args.kwargs["context"]
    assert tls.verify_mode == ssl.CERT_REQUIRED and tls.check_hostname
    smtp.login.assert_called_once_with("bot@example.invalid", "fake")
    message = smtp.send_message.call_args[0][0]
    assert message["To"] == "admin@example.invalid"
    assert [part.get_content_type() for part in message.iter_parts()] == ["text/plain", "text/html"]


# --- the check at the tap, and the limits ----------------------------------------

@pytest.mark.parametrize("change,answer", [
    ("id saved", handlers.SAVE_ID_REFUSED), ("username gone", handlers.SAVE_ID_REFUSED),
    ("unreadable sheet", handlers.TRY_LATER)])
def test_the_sheet_is_read_again_at_the_tap(sent, change, answer):
    directory = make_directory()
    ctx, session = make_ctx(directory), directory._client._session
    assert handlers.SAVE_ID_CALLBACK in ask_expiry(ctx)  # the cache now says there is no ID
    if change == "id saved":
        session.rows[0][-1] = STRANGER
    elif change == "username gone":
        session.rows[0][4] = "renamed_fake"
    else:
        session.fail_with = 503
    assert tap_save(ctx) == [answer]
    assert sent == []


def test_registered_name_and_email_are_never_read(sent):
    directory = make_directory()
    ctx = make_ctx(directory)
    ask_expiry(ctx)
    tap_save(ctx)
    columns = {r.split("!")[1] for call in directory._client._session.batch_calls for r in call}
    assert columns == {"1:1", "E:E", "I:I", "K:K", "L:L"}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(handlers, "time", Mock(monotonic=lambda: now[0]))
    return now


def test_one_request_in_24_hours(sent, clock):
    ctx = make_ctx(make_directory())
    tap_save(ctx)
    clock[0] += handlers.SAVE_ID_WAIT - 1
    assert tap_save(ctx) == [handlers.SAVE_ID_PENDING]
    clock[0] += 1
    assert tap_save(ctx) == [handlers.SAVE_ID_SENT] and len(sent) == 2


# --- through the production webhook app --------------------------------------------

class FakeTelegram(BaseRequest):
    """Answers Bot API calls without a network and keeps the texts that were sent."""
    read_timeout = 1.0

    def __init__(self):
        self.texts = []

    async def initialize(self): pass
    async def shutdown(self): pass

    async def do_request(self, url, method, request_data=None, **_timeouts):
        result = True
        if url.endswith("/getMe"):
            result = {"id": 1, "is_bot": True, "first_name": "Bot", "username": "fake_bot"}
        elif url.endswith("/sendMessage"):
            self.texts.append(request_data.parameters["text"])
            result = {"message_id": 9, "date": 1, "chat": {"id": OWNER, "type": "private"}}
        return 200, json.dumps({"ok": True, "result": result}).encode()


def test_webhook_app_emails_one_request_without_holding_up_other_updates(sent, monkeypatch):
    release = threading.Event()

    def slow_send(*mail):
        release.wait(5)
        sent.append(mail)

    monkeypatch.setattr(mail_client, "send", slow_send)
    telegram = FakeTelegram()
    application = Application.builder().token("1:fake").request(telegram).updater(None).build()
    asgi = app_module.create_app(Settings("1:fake", "test-secret-0123456789", "S", GID, save_id_enabled=True),
                                 application=application, directory=make_directory())
    chat = {"id": OWNER, "type": "private"}
    sender = {"id": OWNER, "is_bot": False, "first_name": "Fake", "username": "alice_fake"}
    tap = {"update_id": 1, "callback_query": {
        "id": "1", "from": sender, "chat_instance": "x", "data": handlers.SAVE_ID_CALLBACK,
        "message": {"message_id": 1, "date": 1, "chat": chat}}}
    ask = {"update_id": 2, "message": {
        "message_id": 2, "date": 1, "chat": chat, "from": {**sender, "id": 7, "username": "bob_fake"},
        "text": "/expiry", "entities": [{"type": "bot_command", "offset": 0, "length": 7}]}}

    async def go():
        headers = {app_module.SECRET_HEADER: "test-secret-0123456789"}
        async with application, httpx.AsyncClient(
                transport=httpx.ASGITransport(asgi), base_url="http://test", headers=headers) as client:
            sending = asyncio.create_task(client.post("/telegram", json=tap))
            try:
                await asyncio.sleep(0.05)
                await asyncio.wait_for(client.post("/telegram", json=ask), 2)
                await asyncio.wait_for(client.post("/telegram", json={**tap, "update_id": 3}), 2)
                assert "31-Oct-2026" in telegram.texts[0] and not sending.done()
            finally:
                release.set()
                assert (await sending).status_code == 200

    asyncio.run(go())
    assert telegram.texts[1:] == [handlers.SAVE_ID_PENDING, handlers.SAVE_ID_SENT]
    assert len(sent) == 1 and "Telegram ID: 42" in sent[0][1]
