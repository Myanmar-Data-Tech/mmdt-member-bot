"""Upcoming events (/events and the button). Made-up feeds only, no network."""
import asyncio
import html
import json
import pathlib
import re
import threading
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Update
from telegram.ext import Application, CommandHandler
from telegram.request import BaseRequest

import handlers
from events import (MYANMAR_TIME, Event, EventsClient, EventsDirectory, EventsUnavailable, Role)
from handlers import BUTTON_NOT_YOURS, EVENTS_CALLBACK, events_reply_for
from tests.fake_events import BASE, FEED, FakeFeedSession, feed, item
from tests.test_points import G1, OTHER, button_update, command_update

EXAMPLE = pathlib.Path(__file__).parent.parent / "docs" / "events-feed-example.xml"
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=MYANMAR_TIME)
WEEKLY = ("Sat, 19 Dec 2026", "Sat, 26 Dec 2026", "Sat, 02 Jan 2027")


def run(coro):
    return asyncio.run(coro)


def fetch(page):
    return EventsClient(FakeFeedSession(page), FEED).fetch()


# -- reading the feed ---------------------------------------------------------

def test_the_documented_example_feed_is_read():
    club, workshop = fetch(EXAMPLE.read_text(encoding="utf-8"))
    assert club == Event(
        title="Example Reading Club", url="https://events.example/events/1", status="open",
        time="19:00-21:00", fees=(("", "Free"),), weekly=True, members_only=True,
        sessions=(date(2027, 1, 6), date(2027, 1, 13)),
        roles=(Role("Facilitator", "5", 2),))  # the MC role is full
    assert workshop.title == "Example Workshop: R&D"
    assert workshop.fees == (("Members", "50,000 MMK"), ("Non-Members", "100,000 MMK"))
    assert (workshop.status, workshop.weekly, workshop.members_only) == ("pending", False, False)


def test_plain_rss_without_the_extra_fields_still_lists_the_event():
    assert fetch(feed(item())) == (Event(
        title="Fake Club", url=BASE + "events/5", status="", time="", fees=(), weekly=False,
        members_only=False),)


@pytest.mark.parametrize("status", ["ended", "cancelled"])
def test_ended_and_cancelled_events_are_skipped(status):
    gone = item("Gone", extra=f"<mmdt:status>{status}</mmdt:status>")
    assert [e.title for e in fetch(feed(gone, item("Next")))] == ["Next"]


def test_a_feed_without_items_means_no_events():
    assert fetch(feed()) == ()


@pytest.mark.parametrize("page", [
    None, ConnectionError("secret url"), "", "<html><body>new design</body></html>", "<rss",
    "<rss/>", feed("<item><title>No link</title></item>"),
    '<!DOCTYPE rss [<!ENTITY a "b">]>' + feed(item("&a;")).partition("?>")[2],
])
def test_an_unreadable_feed_is_unavailable_not_empty(page):
    with pytest.raises(EventsUnavailable) as caught:
        fetch(page)
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("link", [
    "", "http://events.example/events/1", "javascript:alert(1)", "https://evil.example/events/1",
    "https://events.example.evil.example/events/1", "https://events.example@evil.example/events/1",
    "https://events.example:8443/events/1", "https://events.example",
    BASE + "events/" + "1" * 500,
])
def test_events_that_do_not_link_to_the_events_site_are_skipped(link):
    assert [e.title for e in fetch(feed(item("Bad", link), item("Good")))] == ["Good"]


def test_skipped_events_are_counted_in_the_log_without_their_links(caplog):
    fetch(feed(item("Bad", "https://evil.example/events/1"), item("Good")))
    assert "1 event skipped" in caplog.text
    assert "evil" not in caplog.text and "Bad" not in caplog.text


@pytest.mark.parametrize("status", [302, 404, 500])
def test_only_a_200_answer_is_read(status):
    with pytest.raises(EventsUnavailable, match=f"HTTP {status}"):
        EventsClient(FakeFeedSession(feed(item()), status=status), FEED).fetch()


def test_sessions_are_sorted_and_bad_dates_are_skipped():
    dates = ("2027-01-02", "soon", "9999-12-31", "0001-01-01", "2026-12-26")
    days = "".join(f"<mmdt:session>{d}</mmdt:session>" for d in dates)
    assert fetch(feed(item(extra=days)))[0].sessions == (date(2026, 12, 26), date(2027, 1, 2))


@pytest.mark.parametrize("role", [
    'name="" points="5" open="1"', 'name="MC" points="5" open="0"', 'name="MC" points="5"',
    'name="MC" points="&lt;b&gt;" open="1"', 'name="MC" points="5" open="-1"', 'name="MC" open="1"',
])
def test_full_or_malformed_roles_are_hidden(role):
    assert fetch(feed(item(extra=f"<mmdt:role {role}/>")))[0].roles == ()


def test_a_site_that_is_slow_to_wake_up_is_waited_for():
    session = FakeFeedSession(feed(item()))
    EventsClient(session, FEED).fetch()
    assert session.timeout[1] >= 8  # its first answer after a quiet spell once took over 7 s
    assert session.response.closed


def test_the_slowest_refresh_ends_well_inside_the_60_s_request_limit():
    clock = SimpleNamespace(now=0.0)
    session = FakeFeedSession(feed(item()), step=1)
    client = EventsClient(session, FEED, clock=lambda: clock.now)
    connect, read = client._timeout

    def on_read():  # every piece arrives just before the read timeout
        clock.now += read

    session.body["on_read"] = on_read
    clock.now += connect + read  # connection and headers, as slow as allowed
    started = clock.now - connect - read
    with pytest.raises(EventsUnavailable):
        client.fetch()
    assert clock.now - started <= 40


def test_a_feed_that_trickles_in_is_given_up_after_a_while():
    clock = SimpleNamespace(now=0.0)

    def wait():
        clock.now += 1

    session = FakeFeedSession(feed(item()), on_read=wait, step=1)  # 1 byte a second
    with pytest.raises(EventsUnavailable):
        EventsClient(session, FEED, clock=lambda: clock.now).fetch()
    assert clock.now <= 20
    assert session.response.closed


def test_a_feed_that_arrives_in_pieces_is_read():
    session = FakeFeedSession(feed(item()), step=7)
    assert [e.title for e in EventsClient(session, FEED).fetch()] == ["Fake Club"]


def test_a_huge_feed_is_not_read_to_the_end():
    session = FakeFeedSession(feed(item()) + " " * 5_000_000)
    with pytest.raises(EventsUnavailable):
        EventsClient(session, FEED).fetch()
    assert session.response.raw.tell() < 2_000_000


def test_soonest_events_are_shown_even_when_the_feed_lists_them_last():
    """Past events must not use up the places either."""
    def on(day):
        return f"<mmdt:session>{day.isoformat()}</mmdt:session>"

    past = [item(f"Past{i}", extra=on(date(2026, 11, 1))) for i in range(6)]
    coming = [item(f"E{i}", extra=on(date(2027, 3, 31) - timedelta(days=i))) for i in range(11, 19)]
    text = events_reply_for(fetch(feed(*past, *coming)), BASE, NOW)
    assert [f"E{i}" for i in range(11, 19) if f">E{i}<" in text] == [f"E{i}" for i in range(13, 19)]
    assert text.index(">E18<") < text.index(">E13<")
    assert "Past" not in text


# -- cache --------------------------------------------------------------------

def make_directory(session):
    clock = SimpleNamespace(now=1000.0)
    return EventsDirectory(EventsClient(session, FEED), clock=lambda: clock.now), clock


def test_events_are_cached_then_refreshed():
    session = FakeFeedSession(feed(item()))
    directory, clock = make_directory(session)
    run(directory.upcoming())
    run(directory.upcoming())
    assert session.calls == 1
    clock.now += 601
    run(directory.upcoming())
    assert session.calls == 2


def test_old_copy_is_served_when_the_site_is_down_until_it_is_too_old():
    session = FakeFeedSession(feed(item()))
    directory, clock = make_directory(session)
    first = run(directory.upcoming())
    session.page = TimeoutError()
    clock.now += 601
    assert run(directory.upcoming()) == first
    clock.now += 6 * 3600
    with pytest.raises(EventsUnavailable):
        run(directory.upcoming())


def test_waiting_members_share_one_successful_refresh():
    session = FakeFeedSession(feed(item()))
    directory, _ = make_directory(session)

    async def ask():
        return await asyncio.gather(*[directory.upcoming() for _ in range(5)])

    assert [len(r) for r in run(ask())] == [1] * 5
    assert session.calls == 1


def test_a_refresh_that_hangs_is_given_up_and_not_retried_at_once():
    release, calls = threading.Event(), []

    class Hanging:
        def fetch(self):
            calls.append(1)
            release.wait(5)
            return ()

    directory = EventsDirectory(Hanging(), max_wait=0.05)

    async def ask():
        try:
            for _ in range(2):
                with pytest.raises(EventsUnavailable):
                    await directory.upcoming()
        finally:
            release.set()

    run(ask())
    assert len(calls) == 1


def test_the_feed_address_is_never_logged(caplog):
    directory, _ = make_directory(FakeFeedSession(ConnectionError(f"cannot reach {FEED}")))
    with pytest.raises(EventsUnavailable):
        run(directory.upcoming())
    assert "ConnectionError" in caplog.text and "events.example" not in caplog.text


def test_a_refresh_does_not_use_the_threads_of_the_member_sheet():
    names = []
    client = SimpleNamespace(fetch=lambda: names.append(threading.current_thread().name) or ())
    run(EventsDirectory(client).upcoming())
    assert names[0].startswith("events")


def test_waiting_members_share_one_failed_attempt():
    session = FakeFeedSession(TimeoutError())
    directory, clock = make_directory(session)

    async def ask():
        return await asyncio.gather(*[directory.upcoming() for _ in range(5)],
                                    return_exceptions=True)

    assert [type(r) for r in run(ask())] == [EventsUnavailable] * 5
    assert session.calls == 1
    clock.now += 61
    run(ask())
    assert session.calls == 2


# -- the Burmese reply ----------------------------------------------------------

def event(**changes):
    values = dict(title="Fake Club", url="https://events.example/events/5", status="open",
                  time="20:00-21:30", fees=(("", "Free"),), weekly=True, members_only=True,
                  sessions=tuple(datetime.strptime(d, "%a, %d %b %Y").date() for d in WEEKLY),
                  roles=())
    return Event(**{**values, **changes})


def test_the_whole_reply_for_the_example_feed():
    now = datetime(2027, 1, 1, tzinfo=MYANMAR_TIME)
    assert events_reply_for(fetch(EXAMPLE.read_text(encoding="utf-8")), BASE, now) == """\
📅 <b>လာမယ့် MMDT Events များ</b>

<b>1. <a href="https://events.example/events/1">Example Reading Club</a></b>
🗓 ဗုဒ္ဓဟူး၊ 6 ဇန်နဝါရီ 2027 (19:00-21:00)
🔁 အပတ်စဉ် ကျင်းပပါတယ်
💰 အခမဲ့
🔒 MMDT အဖွဲ့ဝင်များအတွက်သာ
✅ စာရင်းသွင်းလို့ရပါပြီ
🙋 Volunteer: Facilitator <b>+5 ပွိုင့်</b> (2 နေရာ လိုပါသေးတယ်)

<b>2. <a href="https://events.example/events/2">Example Workshop: R&amp;D</a></b>
🗓 စနေ၊ 9 ဇန်နဝါရီ 2027 (20:00-22:00)
💰 အဖွဲ့ဝင် 50,000 ကျပ် / အဖွဲ့ဝင်မဟုတ်သူ 100,000 ကျပ်
⏳ စာရင်းသွင်းခြင်း မဖွင့်သေးပါ

⏰ အချိန်အားလုံးက မြန်မာစံတော်ချိန် ဖြစ်ပါတယ်။
🙋 Volunteer လုပ်ချင်ရင် Event နာမည်ကိုနှိပ်ပြီး Member ID နဲ့ Sign in ဝင်လျှောက်ပေးပါဗျာ။

<a href="https://events.example/">📅 MMDT Events တွေ ကြည့်မယ်</a>"""


def test_quotes_in_a_link_cannot_end_the_attribute():
    text = events_reply_for([event(url=BASE + 'events/1?a="b')], BASE, NOW)
    assert 'href="https://events.example/events/1?a=&quot;b"' in text


def test_small_differences_in_the_feed_are_understood():
    text = events_reply_for([event(fees=(("", "free"),))], BASE, NOW)
    assert "အခမဲ့" in text
    evening = datetime(2026, 12, 26, 22, 0, tzinfo=MYANMAR_TIME)
    assert event(time="20:00–21:30").next_session(evening) == date(2027, 1, 2)  # en dash


def test_a_closed_event_says_registration_is_closed():
    assert "🚫 စာရင်းသွင်းခြင်း ပိတ်ထားပါတယ်" in events_reply_for([event(status="closed")], BASE, NOW)


def test_reply_shows_the_next_session_in_burmese():
    text = events_reply_for([event()], BASE, NOW)
    assert "စနေ၊ 26 ဒီဇင်ဘာ 2026" in text
    assert "20:00-21:30" in text
    assert "အခမဲ့" in text
    assert "Free" not in text and "Sat" not in text


@pytest.mark.parametrize("hour,day", [(21, "26 ဒီဇင်ဘာ"), (22, "2 ဇန်နဝါရီ")])
def test_a_session_counts_until_it_ends_in_myanmar_time(hour, day):
    now = datetime(2026, 12, 26, hour, 0, tzinfo=MYANMAR_TIME)
    assert day in events_reply_for([event()], BASE, now)


@pytest.mark.parametrize("now,shown", [
    (datetime(2026, 12, 26, 12, 0), date(2026, 12, 26)),
    (datetime(2026, 12, 27, 0, 10), date(2026, 12, 26)),  # still running after midnight
    (datetime(2026, 12, 27, 0, 30), date(2027, 1, 2)),
])
def test_a_session_that_ends_after_midnight_is_kept_until_it_ends(now, shown):
    late = event(time="22:00-00:30")
    assert late.next_session(now.replace(tzinfo=MYANMAR_TIME)) == shown


@pytest.mark.parametrize("minute,shown", [(59, date(2026, 12, 26)), (0, date(2027, 1, 2))])
def test_server_time_is_converted_to_myanmar_time(minute, shown):
    # 21:30 in Myanmar is 15:00 UTC.
    now = datetime(2026, 12, 26, 14 if minute else 15, minute, tzinfo=timezone.utc)
    assert event().next_session(now) == shown


@pytest.mark.parametrize("time", ["", "20:00"])
def test_a_session_without_an_end_time_counts_for_the_whole_day(time):
    now = datetime(2026, 12, 26, 23, 59, tzinfo=MYANMAR_TIME)
    assert event(time=time).next_session(now) == date(2026, 12, 26)


def test_events_with_only_past_sessions_are_left_out():
    now = datetime(2027, 1, 5, tzinfo=MYANMAR_TIME)
    assert events_reply_for([event()], BASE, now).startswith(handlers.NO_EVENTS)


def test_events_are_sorted_by_next_session_and_undated_ones_come_last():
    later = event(title="Later", sessions=event().sessions[2:])
    text = events_reply_for([event(title="Undated", sessions=()), later, event()], BASE, NOW)
    assert text.index("Fake Club") < text.index("Later") < text.index("Undated")


def test_reply_shows_open_volunteer_roles_and_how_to_apply():
    text = events_reply_for([event(roles=(Role("Facilitator", "5", 2),))], BASE, NOW)
    assert "Facilitator" in text and "+5 ပွိုင့်" in text and "2 နေရာ" in text
    assert handlers.VOLUNTEER_NOTE in text
    assert handlers.VOLUNTEER_NOTE not in events_reply_for([event()], BASE, NOW)


def test_member_and_non_member_fees_are_in_burmese():
    fees = (("Members", "50,000 MMK"), ("Non-Members", "100,000 MMK"))
    text = events_reply_for([event(fees=fees)], BASE, NOW)
    assert "အဖွဲ့ဝင် 50,000 ကျပ်" in text and "အဖွဲ့ဝင်မဟုတ်သူ 100,000 ကျပ်" in text


def test_text_from_the_site_is_escaped():
    text = events_reply_for([event(title="<b>R&D</b>", roles=(Role("<i>", "5", 1),))], BASE, NOW)
    assert "&lt;b&gt;R&amp;D&lt;/b&gt;" in text and "&lt;i&gt;" in text


def test_a_long_list_stays_within_the_telegram_limit():
    many = [event(title="ရှည်" * 200, roles=(Role("Facilitator" * 20, "5", 2),) * 10)] * 30
    assert len(events_reply_for(many, BASE, NOW)) <= 4096


def test_a_reply_with_every_field_long_drops_the_last_events_to_fit():
    """Telegram allows 4096 characters, not counting tags and links."""
    long = "😀&" * 300  # an emoji counts as two characters
    many = [event(title=f"E{i} {long}", time=long, fees=((long, long),) * 3, status="open",
                  roles=(Role(long, "999.99", 9999),) * 5) for i in range(1, 7)]
    text = events_reply_for(many, BASE, NOW)
    visible = html.unescape(re.sub(r"<[^>]+>", "", text))
    assert 3000 < len(visible.encode("utf-16-le")) // 2 <= 4096
    assert "1. E1 " in visible and "6. E6 " not in visible
    assert text.endswith(handlers.events_link(BASE))


# -- Telegram -------------------------------------------------------------------

def context(result=None):
    ctx = Mock()
    directory = Mock()
    directory.upcoming = AsyncMock(**({"side_effect": result} if isinstance(result, Exception)
                                      else {"return_value": result or []}))
    ctx.application.bot_data = {"directory": Mock(), "events_directory": directory,
                                "allowed_groups": frozenset({G1}), "events_url": BASE}
    return ctx, directory


@pytest.mark.parametrize("chat_id,chat_type", [(1, "private"), (G1, "supergroup")])
@pytest.mark.parametrize("username", ["nobody_here", None])
def test_command_answers_anyone_without_reading_the_member_sheet(chat_id, chat_type, username):
    ctx, _ = context()
    update = command_update(chat_id, chat_type, username)
    run(handlers.events_command(update, ctx))
    assert handlers.NO_EVENTS in update.message.reply_text.call_args[0][0]
    assert ctx.application.bot_data["directory"].mock_calls == []


def test_unregistered_group_gets_no_answer():
    ctx, directory = context()
    update = command_update(OTHER, "supergroup", "alice_fake")
    run(handlers.events_command(update, ctx))
    update.message.reply_text.assert_not_awaited()
    directory.upcoming.assert_not_awaited()


@pytest.mark.parametrize("error", [EventsUnavailable("HTTP 500"), RuntimeError("bug")])
def test_when_events_cannot_be_read_the_reply_still_has_the_link(error, caplog):
    ctx, _ = context(error)
    update = command_update(1, "private", "alice_fake")
    run(handlers.events_command(update, ctx))
    text = update.message.reply_text.call_args[0][0]
    assert handlers.EVENTS_UNAVAILABLE in text and BASE in text
    assert str(error) not in caplog.text


def test_button_edits_in_private_and_replies_in_a_group():
    ctx, _ = context()
    private = button_update(1, "private", "alice_fake", EVENTS_CALLBACK)
    private.callback_query.message.is_accessible = True
    run(handlers.events_callback(private, ctx))
    private.callback_query.edit_message_text.assert_awaited_once()
    group = button_update(G1, "supergroup", "alice_fake", EVENTS_CALLBACK)
    group.callback_query.message.reply_to_message = None
    run(handlers.events_callback(group, ctx))
    group.callback_query.message.reply_text.assert_awaited_once()


def test_group_button_is_locked_to_the_member_who_sent_start():
    ctx, directory = context()
    update = button_update(G1, "supergroup", "alice_fake", EVENTS_CALLBACK)
    update.callback_query.message.reply_to_message.from_user.id = 999
    run(handlers.events_callback(update, ctx))
    update.callback_query.answer.assert_awaited_once_with(BUTTON_NOT_YOURS, show_alert=True)
    directory.upcoming.assert_not_awaited()


def callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("command", [handlers.welcome, handlers.expiry_command])
def test_the_events_button_is_shown_only_when_there_is_a_feed(on, command):
    ctx, directory = context()
    ctx.application.bot_data["events_directory"] = directory if on else None
    update = command_update(1, "private", None)
    run(command(update, ctx))
    markup = update.message.reply_text.call_args.kwargs["reply_markup"]
    assert (EVENTS_CALLBACK in callbacks(markup)) is on
    assert callbacks(markup)[:2] == [handlers.EXPIRY_CALLBACK, handlers.POINTS_CALLBACK]


@pytest.mark.parametrize("on", [True, False])
def test_the_events_command_exists_only_when_there_is_a_feed(on):
    application = Application.builder().token("1:fake").updater(None).build()
    application.bot_data["events_directory"] = object() if on else None
    handlers.register(application)
    commands = {c for h in application.handlers[0] if isinstance(h, CommandHandler)
                for c in h.commands}
    assert commands == {"start", "expiry", "points"} | ({"events"} if on else set())


def test_monday_is_spelled_in_standard_unicode_order():
    assert handlers.WEEKDAYS[0] == "\u1010\u1014\u1004\u103a\u1039\u101c\u102c"


class FakeTelegram(BaseRequest):
    """Records what the bot sends; nothing reaches the network."""
    read_timeout = 1.0

    def __init__(self):
        self.sent = []

    async def initialize(self): pass
    async def shutdown(self): pass

    async def do_request(self, url, method, request_data=None, **_):
        name = url.rsplit("/", 1)[1]
        self.sent.append((name, dict(request_data.json_parameters) if request_data else {}))
        me = {"id": 9, "is_bot": True, "first_name": "Fake bot", "username": "fake_bot"}
        result = me if name == "getMe" else True
        if name in ("sendMessage", "editMessageText"):
            result = {"message_id": 6, "date": 1, "chat": {"id": 1, "type": "private"}}
        return 200, json.dumps({"ok": True, "result": result}).encode()


@pytest.mark.parametrize("chat", [{"id": 1, "type": "private"},
                                  {"id": G1, "type": "supergroup", "title": "Fake group"}])
@pytest.mark.parametrize("tap", [True, False])
def test_a_real_update_reaches_the_events_reply(chat, tap):
    """The command and the button, through the real routing, sent as HTML without a preview."""
    user = {"id": 7, "is_bot": False, "first_name": "Fake"}
    message = {"message_id": 5, "date": 1, "chat": chat, "from": user, "text": "/events",
               "entities": [{"type": "bot_command", "offset": 0, "length": 7}]}
    data = {"update_id": 1, "message": message}
    if tap:
        data = {"update_id": 1, "callback_query": {"id": "1", "from": user, "message": message,
                                                   "chat_instance": "1", "data": EVENTS_CALLBACK}}
    telegram = FakeTelegram()
    ctx, directory = context([event()])
    application = (Application.builder().token("1:fake").updater(None)
                   .request(telegram).get_updates_request(FakeTelegram()).build())
    application.bot_data.update(ctx.application.bot_data)
    handlers.register(application)

    async def process():
        async with application:
            await application.process_update(Update.de_json(data, application.bot))

    run(process())
    directory.upcoming.assert_awaited_once()
    replies = [(name, sent) for name, sent in telegram.sent if "Fake Club" in sent.get("text", "")]
    assert [name for name, _ in replies] == [
        "editMessageText" if tap and chat["type"] == "private" else "sendMessage"]
    assert replies[0][1]["parse_mode"] == "HTML"
    assert json.loads(replies[0][1]["link_preview_options"])["is_disabled"] is True


def test_the_deployed_image_and_service_include_events():
    root = pathlib.Path(__file__).parent.parent
    assert " events.py " in (root / "Dockerfile").read_text()
    deploy = (root / ".github/workflows/deploy.yaml").read_text()
    assert "${{ vars.EVENTS_FEED_URL }}" in deploy
    assert "${EVENTS_FEED_URL:+@EVENTS_FEED_URL=${EVENTS_FEED_URL}}" in deploy
