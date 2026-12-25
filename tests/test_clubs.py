"""/clubs: choose a club with a button, then see its facilitators. Fakes only."""
import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from telegram.ext import Application, CallbackQueryHandler, CommandHandler

import handlers
from handlers import (CHOOSE_CLUB, CLUB_BUTTON_NOT_YOURS, CLUBS, NO_FACILITATORS, NOT_REGISTERED,
                      TRY_LATER)
from sheets import (ClubDirectory, ClubsClient, Facilitator, MemberDirectory, SheetsClient,
                    normalize_club)
from tests.fakes import CLUBS_GID, CLUBS_HEADER, CLUBS_ROWS, GID, FakeSheetsSession

G1, OTHER = -1001, -1999
USER, SOMEONE_ELSE = 42, 43
MINDSPACE_TEXT = ("MindSpace Club Facilitators\n\n"
                  "• Fake Host One (@host_one_fake)\n• Fake Host Two (@host_two_fake)")
CHATS = [(USER, "private"), (G1, "supergroup")]


def run(coro):
    return asyncio.run(coro)


def clubs_session(header=None, rows=None):
    return FakeSheetsSession(header or CLUBS_HEADER, CLUBS_ROWS if rows is None else rows,
                             gid=CLUBS_GID, title="clubs")


def club_directory(session=None):
    return ClubDirectory(ClubsClient(session or clubs_session(), "S", CLUBS_GID,
                                     sleep=lambda s: None))


def make_ctx(clubs=None, members=None):
    ctx = Mock()
    ctx.application.bot_data = {
        "directory": MemberDirectory(SheetsClient(members or FakeSheetsSession(), "S", GID,
                                                  sleep=lambda s: None)),
        "clubs": clubs or club_directory(),
        "allowed_groups": frozenset({G1}),
    }
    return ctx


def command(chat_id, chat_type, username="alice_fake"):
    update = Mock()
    update.effective_chat.id, update.effective_chat.type = chat_id, chat_type
    update.effective_user.id, update.effective_user.username = USER, username
    update.message.from_user.id = USER
    update.message.reply_text = AsyncMock(return_value=Mock(message_id=7))
    return update


def tap(chat_id, chat_type, club="mindspace", username="alice_fake", user_id=USER):
    update = Mock()
    q = update.callback_query
    q.data = f"club:{club}"
    q.answer, q.edit_message_text = AsyncMock(), AsyncMock()
    q.from_user.id, q.from_user.username = user_id, username
    q.message.message_id = 7
    q.message.chat.id, q.message.chat.type = chat_id, chat_type
    q.message.reply_to_message.from_user.id = USER
    q.message.reply_text = AsyncMock()
    return update


def tap_reply(update):
    """The one reply to a tap: an edit in a DM, a new message in a group."""
    q = update.callback_query
    if q.message.chat.type == "private":
        q.message.reply_text.assert_not_called()
        return q.edit_message_text.call_args
    q.edit_message_text.assert_not_called()
    return q.message.reply_text.call_args


# --- the flow -----------------------------------------------------------------------

@pytest.mark.parametrize("chat_id,kind", CHATS)
def test_clubs_command_shows_one_button_per_club(chat_id, kind):
    update = command(chat_id, kind)
    run(handlers.clubs_command(update, make_ctx()))
    sent = update.message.reply_text.call_args
    assert sent[0][0] == CHOOSE_CLUB
    rows = sent.kwargs["reply_markup"].inline_keyboard
    assert [[(b.text, b.callback_data) for b in row] for row in rows] == [
        [("MindSpace Club", "club:mindspace")],
        [("IdeaSpace Club", "club:ideaspace")],
        [("Reading Club", "club:reading")],
    ]


@pytest.mark.parametrize("chat_id,kind", CHATS)
def test_tap_shows_all_facilitators_of_that_club_only(chat_id, kind):
    update = tap(chat_id, kind)
    run(handlers.club_callback(update, make_ctx()))
    sent = tap_reply(update)
    assert sent[0][0] == MINDSPACE_TEXT
    assert "parse_mode" not in sent.kwargs  # names are free text, never parsed as HTML
    assert (sent.kwargs["reply_markup"] is not None) == (kind == "private")


def test_missing_name_or_bad_username_still_shows_the_other():
    update = tap(USER, "private", "reading")
    run(handlers.club_callback(update, make_ctx()))
    assert tap_reply(update)[0][0] == (
        "Reading Club Facilitators\n\n• Fake Host Three\n• @host_four_fake")


def test_club_without_facilitators_points_to_the_admin_team():
    for clubs in (club_directory(), club_directory(clubs_session(rows=[]))):
        update = tap(USER, "private", "ideaspace")
        run(handlers.club_callback(update, make_ctx(clubs)))
        assert tap_reply(update)[0][0] == f"IdeaSpace Club\n\n{NO_FACILITATORS}"


# --- who may ask --------------------------------------------------------------------

@pytest.mark.parametrize("chat_id,kind", CHATS)
@pytest.mark.parametrize("username", ["nobody_here", None])
def test_only_listed_members_can_use_it(chat_id, kind, username):
    clubs = Mock()
    clubs.facilitators = AsyncMock()
    asked, tapped = command(chat_id, kind, username), tap(chat_id, kind, username=username)
    run(handlers.clubs_command(asked, make_ctx(clubs)))
    run(handlers.club_callback(tapped, make_ctx(clubs)))
    assert asked.message.reply_text.call_args[0][0] == NOT_REGISTERED
    assert tap_reply(tapped)[0][0] == NOT_REGISTERED
    clubs.facilitators.assert_not_called()


def test_group_buttons_work_only_for_the_member_who_sent_clubs():
    ctx = make_ctx()
    run(handlers.clubs_command(command(G1, "supergroup"), ctx))
    other = tap(G1, "supergroup", username="bob_fake", user_id=SOMEONE_ELSE)
    run(handlers.club_callback(other, ctx))
    other.callback_query.answer.assert_awaited_once_with(CLUB_BUTTON_NOT_YOURS, show_alert=True)
    other.callback_query.message.reply_text.assert_not_called()
    mine = tap(G1, "supergroup")
    run(handlers.club_callback(mine, ctx))
    assert tap_reply(mine)[0][0] == MINDSPACE_TEXT


def test_silent_in_unregistered_group_and_for_inaccessible_message():
    asked, tapped = command(OTHER, "supergroup"), tap(OTHER, "supergroup")
    old = tap(USER, "private")
    old.callback_query.message.is_accessible = False
    run(handlers.clubs_command(asked, make_ctx()))
    run(handlers.club_callback(tapped, make_ctx()))
    run(handlers.club_callback(old, make_ctx()))
    asked.message.reply_text.assert_not_called()
    for update in (tapped, old):
        update.callback_query.message.reply_text.assert_not_called()
        update.callback_query.edit_message_text.assert_not_called()


# --- problems with either tab -------------------------------------------------------

def test_broken_clubs_tab_says_try_later_and_does_not_affect_expiry():
    ctx = make_ctx(club_directory(clubs_session(header=["club", "contact_name", "wrong"])))
    update = tap(USER, "private")
    run(handlers.club_callback(update, ctx))
    assert tap_reply(update)[0][0] == TRY_LATER
    expiry = command(USER, "private")
    run(handlers.expiry_command(expiry, ctx))
    assert expiry.message.reply_text.call_args[0][0] == "Your membership expires on 30-Apr-2027."


def test_unavailable_member_sheet_says_try_later_not_not_registered():
    members = FakeSheetsSession()
    members.fail_with = 403
    update = command(USER, "private")
    run(handlers.clubs_command(update, make_ctx(members=members)))
    assert update.message.reply_text.call_args[0][0] == TRY_LATER


# --- reading the tab ----------------------------------------------------------------

@pytest.mark.parametrize("cell", ["MindSpace Club", "mindspace", " Mind Space ", "MINDSPACE CLUB"])
def test_club_names_are_matched_loosely(cell):
    assert normalize_club(cell) == "mindspace"


def test_every_club_key_and_display_name_match_the_tab():
    for key, name in CLUBS.items():
        assert normalize_club(key) == normalize_club(name) == key


def test_only_the_three_columns_are_read_in_any_order():
    session = clubs_session(["phone", "contact_username", "Club", "Contact Name"],
                            [["000", "@host_one_fake", "Reading", "Fake Host One"]])
    people = run(club_directory(session).facilitators("reading"))
    assert people == [Facilitator("Fake Host One", "host_one_fake")]
    assert all("!A:A" not in r for call in session.batch_calls for r in call)


def test_logs_contain_no_facilitators_or_members(caplog):
    with caplog.at_level(logging.DEBUG):
        run(handlers.club_callback(tap(USER, "private"), make_ctx()))
    assert "club_lookup answered" in caplog.text
    for private in ("Fake Host", "host_one_fake", "alice_fake"):
        assert private not in caplog.text


# --- registration -------------------------------------------------------------------

@pytest.mark.parametrize("enabled", [True, False])
def test_clubs_is_registered_only_when_configured(enabled):
    app = Application.builder().token("1:fake").updater(None).build()
    app.bot_data["clubs"] = club_directory() if enabled else None
    handlers.register(app)
    commands = {c for h in app.handlers[0] if isinstance(h, CommandHandler) for c in h.commands}
    patterns = [h.pattern for h in app.handlers[0]
                if isinstance(h, CallbackQueryHandler) and h.callback is handlers.club_callback]
    assert ("clubs" in commands) is enabled and len(patterns) == int(enabled)
    for pattern in patterns:
        assert all(pattern.match(f"club:{key}") for key in CLUBS)
        for hostile in ("club:", "club:other", "club:mindspace_x", "xclub:mindspace", "mindspace"):
            assert not pattern.match(hostile)
