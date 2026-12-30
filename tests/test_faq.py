"""DM-only interactive /faq guide tests. Static public-safe content, zero Sheet calls."""
import asyncio
import html
from html.parser import HTMLParser
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Chat, InaccessibleMessage, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest

import faq
import handlers
from tests.fakes import FAKE_PRIVATE_VALUES

GROUP, OTHER, USER = -1001, -1999, 42


def make_ctx(events_url=None):
    ctx = Mock()
    ctx.application.bot_data = {
        "directory": Mock(),
        "allowed_groups": frozenset({GROUP}),
    }
    if events_url is not None:
        ctx.application.bot_data["events_url"] = events_url
    ctx.args = []
    return ctx


def command_update(chat_id=USER, chat_type="private", username="alice_fake"):
    update = Mock()
    update.effective_chat.id = chat_id
    update.effective_chat.type = chat_type
    update.effective_user.id = USER
    update.effective_user.username = username
    update.message.chat.type = chat_type
    update.message.reply_text = AsyncMock()
    return update


def callback_update(data, chat_id=USER, chat_type="private", username="alice_fake"):
    update = Mock()
    q = update.callback_query
    q.data = data
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.from_user.id = USER
    q.from_user.username = username
    q.message.chat.id = chat_id
    q.message.chat.type = chat_type
    q.message.is_accessible = True
    q.message.reply_text = AsyncMock()
    return update


def run(coro):
    return asyncio.run(coro)


# --- content, structure and privacy hygiene ----------------------------------

def test_twelve_unique_topics_and_two_column_menu():
    assert len(faq.TOPICS) == 12
    keys = [t.key for t in faq.TOPICS]
    assert len(set(keys)) == 12
    pat = re.compile(faq.FAQ_CALLBACK_PATTERN)
    assert pat.match(faq.FAQ_MENU_CALLBACK)

    rows = faq.menu_keyboard().inline_keyboard
    assert len(rows) == 6
    assert all(len(row) == 2 for row in rows)
    button_data = [b.callback_data for row in rows for b in row]
    assert button_data == [f"{faq.FAQ_PREFIX}{t.key}" for t in faq.TOPICS]
    for data in button_data:
        assert pat.match(data)
    for topic in faq.TOPICS:
        assert topic.button_label.strip()
        assert topic.title.strip()
        assert topic.category in (faq.CATEGORY_ESSENTIALS, faq.CATEGORY_LEARNING, faq.CATEGORY_GROWTH)
        assert topic.access in (faq.ACCESS_OPEN, faq.ACCESS_READ_ONLY)
        assert topic.purpose.strip()
        assert len(topic.highlights) >= 2
        assert len(topic.tips) >= 1


def test_menu_lists_all_three_categories():
    for label in ("Community Essentials", "Technical &amp; Learning", "Clubs &amp; Growth"):
        assert label in faq.FAQ_MENU_TEXT


def _render(topic: faq.FaqTopic, events_url: str = "https://events.example.test/",
            points_goal: int | None = None, attendance_points: int | None = None,
            facilitator_points: int | None = None) -> str:
    return faq.render_topic(
        topic,
        points_goal=handlers.POINTS_GOAL if points_goal is None else points_goal,
        attendance_points=handlers.ATTENDANCE_POINTS if attendance_points is None else attendance_points,
        facilitator_points=handlers.FACILITATOR_POINTS if facilitator_points is None else facilitator_points,
        events_link_html=handlers.events_link(events_url),
    )


class _TelegramHTMLValidator(HTMLParser):
    ALLOWED_TAGS = frozenset({"b", "i", "code", "a"})

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        assert tag in self.ALLOWED_TAGS, f"disallowed tag <{tag}>"
        if tag == "a":
            attr_map = dict(attrs)
            assert attr_map.get("href"), "<a> tag must include href"
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack and self.stack[-1] == tag, f"mismatched </{tag}>"
        self.stack.pop()

    def handle_data(self, data):
        assert "<" not in data and ">" not in data, f"stray angle bracket in {data!r}"


def _assert_valid_telegram_html(markup: str) -> None:
    assert re.search(r"&(?!(?:amp|lt|gt|quot);)", markup) is None, f"bare & in {markup!r}"
    parser = _TelegramHTMLValidator()
    parser.feed(markup)
    parser.close()
    assert parser.stack == [], f"unclosed tags {parser.stack}"


def test_rendered_topics_have_structured_sections_and_fit_telegram_limit():
    for topic in faq.TOPICS:
        text = _render(topic)
        assert len(text) < 4096
        assert f"<i>{html.escape(topic.category)} · {html.escape(topic.access)}</i>" in text
        for section in ("ဘာအတွက်လဲ", "အဓိက ပါဝင်တာတွေ", "အသုံးပြုနည်း"):
            assert section in text


def test_all_faq_html_is_valid_telegram_html():
    _assert_valid_telegram_html(faq.FAQ_MENU_TEXT)
    for topic in faq.TOPICS:
        _assert_valid_telegram_html(_render(topic))


def test_subscriber_topic_uses_passed_points_constants():
    topic = faq.TOPICS_BY_KEY["subscriber"]
    text = _render(topic, points_goal=30, attendance_points=2, facilitator_points=7)
    assert "30 points" in text
    assert "+2" in text
    assert "+7" in text


def test_aliases_are_unique_across_topics():
    seen: dict[str, str] = {}
    for topic in faq.TOPICS:
        for alias in topic.aliases:
            assert alias not in seen, f"duplicate alias {alias!r} in {seen[alias]} and {topic.key}"
            seen[alias] = topic.key


def test_topic_keyboard_prev_next_wraps_around():
    pat = re.compile(faq.FAQ_CALLBACK_PATTERN)
    for idx, topic in enumerate(faq.TOPICS):
        rows = faq.topic_keyboard(topic).inline_keyboard
        assert len(rows) == 2
        assert len(rows[0]) == 2
        prev_cb, next_cb = rows[0][0].callback_data, rows[0][1].callback_data
        expected_prev = f"{faq.FAQ_PREFIX}{faq.TOPICS[(idx - 1) % len(faq.TOPICS)].key}"
        expected_next = f"{faq.FAQ_PREFIX}{faq.TOPICS[(idx + 1) % len(faq.TOPICS)].key}"
        assert prev_cb == expected_prev
        assert next_cb == expected_next
        assert pat.match(prev_cb) and pat.match(next_cb)
        assert len(rows[1]) == 1 and rows[1][0].callback_data == faq.FAQ_MENU_CALLBACK


def test_faq_content_contains_no_private_data_or_outdated_links():
    parts = [faq.FAQ_MENU_TEXT]
    for t in faq.TOPICS:
        parts.extend([t.button_label, t.title, t.category, t.access, t.purpose,
                      *t.highlights, *t.tips, *t.aliases])
    blob = "\n".join(parts)
    forbidden = (
        "@",
        "gmail.com",
        "istarvz.com",
        "zoom.us",
        "meet.google.com",
        "t.me/c/",
        "docs.google.com",
        "forms.gle",
        "canva.com",
        "canva.link",
        "script.google.com",
        "padlet.com",
        "datacamp",
    )
    for item in forbidden:
        assert item not in blob.lower()
    for private in FAKE_PRIVATE_VALUES:
        assert str(private) not in blob


@pytest.mark.parametrize("query,expected_key", [
    ("python", "python"),
    ("PY", "python"),
    ("py101", "python"),
    ("rules", "rules"),
    ("guidelines", "rules"),
    ("handbook", "rules"),
    ("ml", "ml_ai"),
    ("ai", "ml_ai"),
    ("ml & ai", "ml_ai"),
    ("sql", "sql"),
    ("viz", "dataviz"),
    ("dataviz", "dataviz"),
    ("english", "english"),
    ("security", "security"),
    ("reading", "reading"),
    ("book", "reading"),
    ("teashop", "reading"),
    ("wellbeing", "wellbeing"),
    ("mindspace", "wellbeing"),
    ("walking", "wellbeing"),
    ("subscriber", "subscriber"),
    ("points", "subscriber"),
    ("announcements", "announcements"),
    ("rd", "announcements"),
    ("general", "general"),
    ("security engineering", "security"),
    ("rules and regulations", "rules"),
    ("subscriber_access", "subscriber"),
    ("q&a", "general"),
    ("r&d", "announcements"),
])
def test_resolve_topic_matches_shortcuts(query, expected_key):
    topic = faq.resolve_topic(query)
    assert topic is not None and topic.key == expected_key


def test_resolve_topic_returns_none_for_blank_or_unknown():
    assert faq.resolve_topic("") is None
    assert faq.resolve_topic("   ") is None
    assert faq.resolve_topic("a") is None
    assert faq.resolve_topic("pr") is None
    assert faq.resolve_topic("help") is None
    assert faq.resolve_topic("in") is None
    assert faq.resolve_topic("re") is None
    assert faq.resolve_topic("nonexistent_topic_xyz") is None


@pytest.mark.parametrize("query,expected_key", [
    ("pyth", "python"),
    ("ann", "announcements"),
    ("secur", "security"),
    ("wellb", "wellbeing"),
])
def test_resolve_topic_supports_unambiguous_prefixes(query, expected_key):
    topic = faq.resolve_topic(query)
    assert topic is not None and topic.key == expected_key


# --- /faq command ------------------------------------------------------------

@pytest.mark.parametrize("username", ["alice_fake", "nobody_here", None])
def test_faq_command_in_dm_shows_menu_without_sheet_lookup(username):
    ctx = make_ctx()
    update = command_update(username=username)
    run(handlers.faq_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []
    update.message.reply_text.assert_awaited_once()
    args, kwargs = update.message.reply_text.call_args
    assert args[0] == faq.FAQ_MENU_TEXT
    assert kwargs["reply_markup"] == faq.menu_keyboard()
    assert kwargs["parse_mode"] == ParseMode.HTML
    assert kwargs["link_preview_options"].is_disabled is True


def test_faq_command_with_topic_arg_opens_topic_directly():
    ctx = make_ctx()
    ctx.args = ["python"]
    update = command_update()
    run(handlers.faq_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []
    args, kwargs = update.message.reply_text.call_args
    assert "Learning Resources - Python" in args[0]
    assert kwargs["reply_markup"] == faq.topic_keyboard(faq.TOPICS_BY_KEY["python"])


def test_faq_command_with_unknown_arg_falls_back_to_menu_without_echo():
    ctx = make_ctx()
    ctx.args = ["secret_probe_value"]
    update = command_update()
    run(handlers.faq_command(update, ctx))
    args, kwargs = update.message.reply_text.call_args
    assert args[0] == faq.FAQ_MENU_TEXT
    assert "secret_probe_value" not in args[0]
    assert kwargs["reply_markup"] == faq.menu_keyboard()


@pytest.mark.parametrize("chat_id", [GROUP, OTHER])
def test_faq_command_is_ignored_in_groups(chat_id):
    ctx = make_ctx()
    update = command_update(chat_id=chat_id, chat_type="supergroup")
    run(handlers.faq_command(update, ctx))
    assert ctx.application.bot_data["directory"].method_calls == []
    update.message.reply_text.assert_not_called()


def test_faq_command_is_registered_private_only():
    from telegram.ext import Application, CommandHandler
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    faq_handlers = [
        h for h in app.handlers[0]
        if isinstance(h, CommandHandler) and "faq" in h.commands
    ]
    assert len(faq_handlers) == 1
    dm_msg = Update.de_json(
        {"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": USER, "type": "private"}, "text": "/faq"}},
        bot=None,
    )
    grp_msg = Update.de_json(
        {"update_id": 2, "message": {"message_id": 2, "date": 1, "chat": {"id": GROUP, "type": "supergroup"}, "text": "/faq"}},
        bot=None,
    )
    assert faq_handlers[0].filters.check_update(dm_msg)
    assert not faq_handlers[0].filters.check_update(grp_msg)


def _chosen_handler(text, chat_type="private", chat_id=USER):
    from telegram.ext import Application
    bot = SimpleNamespace(username="fake_mmdt_bot", defaults=None)
    word = text.split()[0]
    update = Update.de_json({
        "update_id": 1,
        "message": {
            "message_id": 1, "date": 1, "text": text,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": USER, "is_bot": False, "first_name": "Fake"},
            "entities": [{"type": "bot_command", "offset": 0, "length": len(word)}],
        },
    }, bot)
    app = Application.builder().token("1:fake").updater(None).build()
    handlers.register(app)
    for handler in app.handlers[0]:
        if handler.check_update(update) not in (None, False):
            return handler.callback
    return None


@pytest.mark.parametrize("text", ["/faq", "/FAQ", "/faq python", "/faq@fake_mmdt_bot"])
def test_faq_routes_before_unknown_command_in_dm(text):
    assert _chosen_handler(text, chat_type="private", chat_id=USER) is handlers.faq_command


@pytest.mark.parametrize("chat_type", ["group", "supergroup"])
@pytest.mark.parametrize("text", ["/faq", "/faq python"])
def test_faq_stays_silent_in_groups_under_full_routing(chat_type, text):
    assert _chosen_handler(text, chat_type=chat_type, chat_id=GROUP) is None


# --- faq callback ------------------------------------------------------------

def test_faq_callback_switches_every_topic_and_back_to_menu():
    ctx = make_ctx()
    for topic in faq.TOPICS:
        update = callback_update(f"{faq.FAQ_PREFIX}{topic.key}")
        run(handlers.faq_callback(update, ctx))
        q = update.callback_query
        q.answer.assert_awaited_once_with()
        args, kwargs = q.edit_message_text.call_args
        assert html.escape(topic.title) in args[0]
        assert kwargs["reply_markup"] == faq.topic_keyboard(topic)
        assert kwargs["parse_mode"] == ParseMode.HTML
        assert kwargs["link_preview_options"].is_disabled is True

    back = callback_update(faq.FAQ_MENU_CALLBACK)
    run(handlers.faq_callback(back, ctx))
    assert back.callback_query.edit_message_text.call_args.args[0] == faq.FAQ_MENU_TEXT
    assert back.callback_query.edit_message_text.call_args.kwargs["reply_markup"] == faq.menu_keyboard()
    assert ctx.application.bot_data["directory"].method_calls == []


def test_subscriber_topic_escapes_configured_events_url():
    ctx = make_ctx(events_url='https://events.example.test/?a=1&b="2"')
    update = callback_update("faq:subscriber")
    run(handlers.faq_callback(update, ctx))
    text = update.callback_query.edit_message_text.call_args.args[0]
    assert (
        '<a href="https://events.example.test/?a=1&amp;b=&quot;2&quot;">'
        f"{handlers.EVENTS_LINK_TEXT}</a>"
    ) in text


def test_faq_callback_handles_bad_request_gracefully():
    update = callback_update("faq:python")
    update.callback_query.edit_message_text = AsyncMock(side_effect=BadRequest("message is not modified"))
    run(handlers.faq_callback(update, make_ctx()))
    update.callback_query.answer.assert_awaited_once_with()


@pytest.mark.parametrize("chat_id", [GROUP, OTHER])
def test_faq_callback_is_silent_in_groups(chat_id):
    ctx = make_ctx()
    update = callback_update("faq:python", chat_id=chat_id, chat_type="supergroup")
    run(handlers.faq_callback(update, ctx))
    q = update.callback_query
    q.answer.assert_awaited_once_with()
    q.edit_message_text.assert_not_called()
    q.message.reply_text.assert_not_called()
    assert ctx.application.bot_data["directory"].method_calls == []


def test_faq_callback_refuses_none_and_inaccessible_messages():
    ctx = make_ctx()
    parsed = Update.de_json(
        {
            "update_id": 1,
            "callback_query": {
                "id": "1",
                "from": {"id": USER, "is_bot": False, "first_name": "Fake", "username": "alice_fake"},
                "chat_instance": "x",
                "data": "faq:python",
                "message": {"message_id": 1, "date": 0, "chat": {"id": USER, "type": "private"}},
            },
        },
        bot=None,
    )
    for msg in (None, InaccessibleMessage(Chat(USER, "private"), message_id=1),
                parsed.callback_query.message):
        update = callback_update("faq:python")
        update.callback_query.message = msg
        run(handlers.faq_callback(update, ctx))
        update.callback_query.answer.assert_awaited_once_with()
        update.callback_query.edit_message_text.assert_not_called()
    assert ctx.application.bot_data["directory"].method_calls == []


def test_dockerfile_copies_faq_module():
    dockerfile = (pathlib.Path(__file__).resolve().parent.parent / "Dockerfile").read_text()
    assert "faq.py" in dockerfile
