"""Matching a member by the optional tele_id column. Fakes only."""
import asyncio
from datetime import date
from unittest.mock import AsyncMock, Mock

import pytest

import handlers
from sheets import (SHARED_SENDER_IDS, Found, HeaderError, MemberDirectory, NotRegistered, PointsFound,
                    SheetsClient)
from tests.fakes import GID, HEADER, ROWS, FakeSheetsSession

OWNER, STRANGER = 42, 99
FOUND = Found(date(2027, 4, 30))


def make_directory(alice_id="", header=("tele_id",), extra=()):
    rows = [row + [alice_id if row[4] == "alice_fake" else ""] for row in ROWS] + list(extra)
    session = FakeSheetsSession(header=HEADER + list(header), rows=rows)
    return MemberDirectory(SheetsClient(session, "S", GID, sleep=lambda s: None))


@pytest.mark.parametrize("cell", [OWNER, float(OWNER), f" {OWNER} "])
def test_saved_id_is_checked_instead_of_the_username(cell):
    d = make_directory(cell)
    assert asyncio.run(d.lookup("renamed_fake", OWNER)) == FOUND
    assert asyncio.run(d.lookup(None, OWNER)) == FOUND
    assert asyncio.run(d.lookup_points(None, OWNER)) == PointsFound(19.0)
    assert asyncio.run(d.lookup_points(None, OWNER)).expires == FOUND.expires  # == ignores the date
    assert asyncio.run(d.lookup("alice_fake", STRANGER)) == NotRegistered()


def test_username_is_used_while_no_id_is_saved():
    assert asyncio.run(make_directory("").lookup("alice_fake", OWNER)) == FOUND


@pytest.mark.parametrize("cell", ["not an id", 0, 42.5])
def test_unreadable_id_locks_the_row(cell):
    d = make_directory(cell)
    assert asyncio.run(d.lookup("alice_fake", OWNER)) == NotRegistered()
    assert asyncio.run(d.lookup_points("alice_fake", OWNER)) == NotRegistered()


@pytest.mark.parametrize("first,second", [(OWNER, ""), ("", OWNER), ("unreadable", "")])
def test_a_saved_id_locks_every_row_with_that_username(first, second):
    d = make_directory(first, extra=[ROWS[0] + [second]])
    assert asyncio.run(d.lookup("alice_fake", STRANGER)) == NotRegistered()
    if OWNER in (first, second):
        assert asyncio.run(d.lookup("alice_fake", OWNER)) == FOUND


def test_a_row_without_username_and_id_answers_nobody():
    blank = ["" if value == "alice_fake" else value for value in ROWS[0]] + [""]
    d = make_directory(extra=[blank, ROWS[1] + [""]])  # not last: Sheets drops empty cells at the end
    assert asyncio.run(d.lookup(None, STRANGER)) == NotRegistered()


@pytest.mark.parametrize("shared", sorted(SHARED_SENDER_IDS))
def test_an_id_shared_by_many_senders_answers_nobody(shared):
    d = make_directory(shared)
    assert asyncio.run(d.lookup(None, shared)) == NotRegistered()
    assert asyncio.run(d.lookup("alice_fake", OWNER)) == NotRegistered()


@pytest.mark.parametrize("cell,warning", [
    ("not an id", "1 tele_id cells are not valid IDs; those rows match nobody"), (OWNER, None), ("", None)])
def test_invalid_ids_are_counted_in_the_log(caplog, cell, warning):
    asyncio.run(make_directory(cell).lookup("bob_fake", STRANGER))
    assert [r.getMessage() for r in caplog.records if r.levelname == "WARNING"] == ([warning] if warning else [])


def test_duplicated_id_column_is_refused():
    with pytest.raises(HeaderError):
        asyncio.run(make_directory(header=("tele_id", "tele_id")).lookup("alice_fake", OWNER))


def test_only_the_needed_columns_are_read():
    directory = make_directory(OWNER)
    asyncio.run(directory.lookup(None, OWNER))
    columns = {r.split("!")[1] for call in directory._client._session.batch_calls for r in call}
    assert columns == {"1:1", "E:E", "I:I", "K:K", "L:L"}


@pytest.mark.parametrize("command,answer", [(handlers.expiry_command, "30-Apr-2027"),
                                            (handlers.points_command, "19")])
def test_commands_match_the_senders_id(command, answer):
    def ask(user_id, username):
        ctx, update = Mock(), Mock()
        ctx.application.bot_data = {"directory": make_directory(OWNER)}
        update.effective_chat.type = "private"
        update.effective_user.id, update.effective_user.username = user_id, username
        update.message.reply_text = AsyncMock()
        asyncio.run(command(update, ctx))
        return update.message.reply_text.call_args.args[0]

    assert answer in ask(OWNER, "renamed_fake") and answer in ask(OWNER, None)
    assert ask(STRANGER, "alice_fake") == handlers.NOT_REGISTERED
