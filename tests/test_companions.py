import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from companions import (ART, PREFIX, QUESTIONS, STAGES, TYPES, _send_picture, result_index,
                        screen, stage_for)
from sheets import NotRegistered, PointsFound


def test_majority_and_tie():
    assert result_index("220") == 2
    assert result_index("014") == 4


def test_callback_data_fits_telegram_limit():
    for answers in ("", "0", "05"):
        _, markup = screen(answers)
        assert all(len(r[0].callback_data.encode()) <= 64 for r in markup.inline_keyboard)


def test_quiz_ends_with_a_type():
    text, markup = screen("1" * len(QUESTIONS))
    assert TYPES[1][0] in text
    assert markup.inline_keyboard[0][0].callback_data == PREFIX


@pytest.mark.parametrize("points,stage", [(0, 0), (4.9, 0), (5, 1), (10, 2), (19, 2), (20, 3)])
def test_stage_for(points, stage):
    assert stage_for(points) == stage


def test_every_character_has_every_stage_picture():
    for name, _ in TYPES:
        for stage in range(len(STAGES)):
            assert (ART / f"{name.split()[-1].lower()}_{stage}.png").is_file()


@pytest.mark.parametrize("result,sent", [(PointsFound(12), 1), (NotRegistered(), 0)])
def test_picture_uses_own_points(result, sent):
    context, message = Mock(), Mock(reply_photo=AsyncMock())
    lookup = AsyncMock(return_value=result)
    context.application.bot_data = {"directory": Mock(lookup_points=lookup)}
    asyncio.run(_send_picture(context, message, "alice_fake", 0))
    lookup.assert_awaited_once_with("alice_fake")
    assert message.reply_photo.await_count == sent
