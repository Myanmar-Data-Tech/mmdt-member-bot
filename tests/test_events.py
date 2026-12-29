import asyncio
from datetime import date, timedelta
from unittest.mock import AsyncMock, Mock

from events import Event, upcoming_events
import handlers


GROUP = -1001
TODAY = date(2027, 1, 1)


def sample_events():
    return (
        Event("later", "Later event", TODAY + timedelta(days=12), "Online",
              "Later details", "https://example.invalid/register/later"),
        Event("soon", "Soon event", TODAY + timedelta(days=2), "Yangon",
              "Soon details", "https://example.invalid/register/soon"),
        Event("past", "Past event", TODAY - timedelta(days=1), "Online",
              "Past details", "https://example.invalid/register/past"),
    )


def make_context(events):
    context = Mock()
    context.application.bot_data = {
        "allowed_groups": frozenset({GROUP}),
        "events": events,
    }
    return context


def command_update(chat_type="private", chat_id=1):
    update = Mock()
    update.effective_chat.type = chat_type
    update.effective_chat.id = chat_id
    update.message.reply_text = AsyncMock()
    return update


def callback_update(data, chat_type="private", chat_id=1):
    update = Mock()
    query = update.callback_query
    query.data = data
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.message.is_accessible = True
    query.message.chat.type = chat_type
    query.message.chat.id = chat_id
    query.message.reply_text = AsyncMock()
    return update


def run(coro):
    asyncio.run(coro)


def test_upcoming_events_sort_nearest_first_and_skip_past():
    ordered = upcoming_events(sample_events(), TODAY)
    assert [event.id for event in ordered] == ["soon", "later"]


def test_events_command_lists_nearest_first_with_detail_buttons(monkeypatch):
    monkeypatch.setattr(handlers, "upcoming_events",
                        lambda events: upcoming_events(events, TODAY))
    update = command_update()
    run(handlers.events_command(update, make_context(sample_events())))

    text, markup = update.message.reply_text.call_args.args[0], (
        update.message.reply_text.call_args.kwargs["reply_markup"]
    )
    assert text == handlers._event_list_text(upcoming_events(sample_events(), TODAY))
    assert [row[0].callback_data for row in markup.inline_keyboard] == [
        "event:soon", "event:later",
    ]


def test_event_detail_has_registration_link_and_back_button(monkeypatch):
    monkeypatch.setattr(handlers, "upcoming_events",
                        lambda events: upcoming_events(events, TODAY))
    update = callback_update("event:soon")
    run(handlers._events_callback(update, make_context(sample_events())))

    query = update.callback_query
    query.answer.assert_awaited_once_with()
    text = query.edit_message_text.call_args.args[0]
    markup = query.edit_message_text.call_args.kwargs["reply_markup"]
    assert "Soon event" in text and "Soon details" in text and "03 January 2027" in text
    assert markup.inline_keyboard[0][0].url == "https://example.invalid/register/soon"
    assert markup.inline_keyboard[1][0].callback_data == handlers.EVENTS_LIST_CALLBACK


def test_event_callback_does_not_show_past_or_unknown_event(monkeypatch):
    monkeypatch.setattr(handlers, "upcoming_events",
                        lambda events: upcoming_events(events, TODAY))
    for event_id in ("past", "unknown"):
        update = callback_update(f"event:{event_id}")
        run(handlers._events_callback(update, make_context(sample_events())))
        query = update.callback_query
        query.answer.assert_awaited_once_with("ဒီ Event ကို ရှာမတွေ့ပါဘူးဗျာ။", show_alert=True)
        query.edit_message_text.assert_not_called()


def test_event_details_in_registered_group_reply_without_editing():
    update = callback_update("event:soon", "supergroup", GROUP)
    run(handlers._events_callback(update, make_context(sample_events())))
    query = update.callback_query
    query.message.reply_text.assert_awaited_once()
    query.edit_message_text.assert_not_called()
    assert query.message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard[0][0].url \
        == "https://example.invalid/register/soon"


def test_events_command_is_silent_in_unregistered_group():
    update = command_update("supergroup", -999)
    run(handlers.events_command(update, make_context(sample_events())))
    update.message.reply_text.assert_not_called()
