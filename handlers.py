"""Telegram handlers. Three actions: "My expiry" (/expiry), "My MMDT point" (/points) and upcoming
events (/events), each as a command or a button. The first two contain only the asker's own date
or points; /events shows public EventHub information, never reads the member sheet and is off until
EVENTS_FEED_URL is set.

Safety choices:
- The username used for the lookup always comes from the Telegram sender
  (`query.from_user`), never from callback data. The callback data is a constant.
- Who may ask is decided by the Sheet (the sender's username in `tele_name`), not by
  Telegram group membership, so the bot needs no admin rights. Groups not in
  ALLOWED_GROUP_IDS are ignored and left (a plain id lookup, no Telegram call).
- Nothing about users (names, dates, ids) is logged.
"""
from __future__ import annotations

import html
import logging
import re
from collections import OrderedDict
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from math import ceil
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions, Update
from telegram.constants import MessageLimit, ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from config import DEFAULT_EVENTS_URL
from events import MAX_EVENTS, MAX_ROLES, MYANMAR_TIME, Event, EventsUnavailable
from sheets import (Ambiguous, Found, NoDate, NoPoints, NotRegistered, PointsFound,
                    PointsResult, Result, SourceUnavailable)

log = logging.getLogger("mmdt_bot.handlers")

# Sender ids that are not one person: GroupAnonymousBot (anonymous admin), the channel bot
# (a channel posting as itself) and Telegram's service account (linked-channel posts).
SHARED_SENDER_IDS = frozenset({1087968824, 136817688, 777000})
REQUESTERS_KEPT = 5000  # newest group /start replies whose requester is remembered

EXPIRY_CALLBACK = "expiry"
POINTS_CALLBACK = "points"
EVENTS_CALLBACK = "events"

# Reply texts. CANNOT_CONFIRM_POINTS (ambiguous rows) and NO_POINTS currently share wording.
CANNOT_CONFIRM_POINTS = "Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
NO_POINTS = "Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
WELCOME = "MMDT Member Bot လေးကနေကြိုဆိုပါတယ်။ နေကောင်းကျန်းမာရဲ့လားဗျာ။"
NOT_REGISTERED = "သင့်ရဲ့ telegram account နဲ့ membership ရှာလို့မတွေ့ပါဘူးဗျာ။Telegram Name Change ထားတာဆိုရင်တော့ပြောင်းတဲ့ Request တင်ရပါတယ်ဗျာ။ တင်ပြီးသားစစ်မရတာဆိုရင်တော့  Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
CANNOT_CONFIRM = "သင့် membership အတွက် expiry date ကိုမတွေ့လို့ပါဗျာ ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
# Points rules: balance needed for renewal, and what each kind of event is worth.
POINTS_GOAL = 20
ATTENDANCE_POINTS = 1
FACILITATOR_POINTS = 5
REWARD_NOTE = "💡 ရရှိနိုင်တဲ့ ပွိုင့်တွေက Event အလိုက် ကွာခြားနိုင်ပါတယ်။"
EVENTS_LINK_TEXT = "📅 MMDT Events တွေ ကြည့်မယ်"
# Upcoming events.
EVENTS_TITLE = "📅 <b>လာမယ့် MMDT Events များ</b>"
NO_EVENTS = "လောလောဆယ် လာမယ့် Event မရှိသေးပါဘူးဗျာ။"
EVENTS_UNAVAILABLE = "Events စာရင်းကို အခု ကြည့်လို့မရသေးပါဘူးဗျာ။ အောက်က Link မှာ ဝင်ကြည့်ပေးပါဗျာ။"
TIME_NOTE = "⏰ အချိန်အားလုံးက မြန်မာစံတော်ချိန် ဖြစ်ပါတယ်။"
VOLUNTEER_NOTE = "🙋 Volunteer လုပ်ချင်ရင် Event နာမည်ကိုနှိပ်ပြီး Member ID နဲ့ Sign in ဝင်လျှောက်ပေးပါဗျာ။"
TITLE_KEPT = 80  # longest event title shown
ROLE_KEPT = 30  # longest volunteer role name shown
EVENT_STATUS = {
    "open": "✅ စာရင်းသွင်းလို့ရပါပြီ",
    "pending": "⏳ စာရင်းသွင်းခြင်း မဖွင့်သေးပါ",
    "closed": "🚫 စာရင်းသွင်းခြင်း ပိတ်ထားပါတယ်",
}
FEE_LABELS = {"Members": "အဖွဲ့ဝင်", "Non-Members": "အဖွဲ့ဝင်မဟုတ်သူ"}
WEEKDAYS = ("တနင်္လာ", "အင်္ဂါ", "ဗုဒ္ဓဟူး", "ကြာသပတေး", "သောကြာ", "စနေ", "တနင်္ဂနွေ")
MONTHS = ("ဇန်နဝါရီ", "ဖေဖော်ဝါရီ", "မတ်", "ဧပြီ", "မေ", "ဇွန်", "ဇူလိုင်", "ဩဂုတ်", "စက်တင်ဘာ",
          "အောက်တိုဘာ", "နိုဝင်ဘာ", "ဒီဇင်ဘာ")
# Private pop-up for a member who taps a button on another member's group /start reply.
BUTTON_NOT_YOURS = "ဒီခလုတ်က တခြားသူရဲ့ /start အတွက်ပါဗျာ။ ကိုယ်တိုင်စစ်ချင်ရင် /start (သို့) /expiry, /points ကိုရိုက်ပေးပါဗျာ။"
TRY_LATER = "ကျွန်တော်နည်းနည်းအယ်ရာတက်နေလို့ ခနစောင့်ပြီးပြန်မေးပေးပါဗျာ။"


def keyboard(events: bool = False) -> InlineKeyboardMarkup:
    """The two member buttons, plus upcoming events when there is a feed; callback data is
    constant and carries no user data."""
    rows = [[
        InlineKeyboardButton("📅 My expiry", callback_data=EXPIRY_CALLBACK),
        InlineKeyboardButton("⭐ My MMDT point", callback_data=POINTS_CALLBACK),
    ]]
    if events:
        rows.append([InlineKeyboardButton("🗓 လာမယ့် Events များ", callback_data=EVENTS_CALLBACK)])
    return InlineKeyboardMarkup(rows)


def _events_on(application: Application) -> bool:
    """Whether EVENTS_FEED_URL is set. Without it members see no events command or button."""
    return application.bot_data.get("events_directory") is not None


def reply_for(result: Result, today: Optional[date] = None) -> str:
    """Expiry reply text for a lookup result."""
    if isinstance(result, Found):
        verb = "expired" if result.expires < (today or date.today()) else "expires"
        return f"Your membership {verb} on {result.expires:%d-%b-%Y}."
    if isinstance(result, NotRegistered):
        return NOT_REGISTERED
    return CANNOT_CONFIRM  # NoDate and Ambiguous: do not guess


def _amount(value: Decimal) -> str:
    """Plain decimal text without trailing zeros (20.50 -> "20.5", 0 -> "0")."""
    return format(value.normalize(), "f") if value else "0"


def _plans(remaining: Decimal) -> str:
    """Show attendance, one mixed option when useful, and facilitation."""
    attendances = ceil(remaining / ATTENDANCE_POINTS)
    facilitations = ceil(remaining / FACILITATOR_POINTS)
    lines = [
        "<b>ပွိုင့်ပြည့်ဖို့ ရွေးချယ်စရာတွေ</b>",
        f"📖 Event {attendances} ခု တက်ရောက်မယ်",
    ]
    if facilitations > 1:
        mixed_facilitations = facilitations - 1
        points_left = remaining - mixed_facilitations * FACILITATOR_POINTS
        mixed_attendances = ceil(points_left / ATTENDANCE_POINTS)
        lines.append(
            f"🤝 Facilitator အဖြစ် {mixed_facilitations} ကြိမ် ကူညီပြီး "
            f"Event {mixed_attendances} ခု တက်ရောက်မယ်"
        )
    lines.append(f"🎤 Facilitator အဖြစ် {facilitations} ကြိမ် ပါဝင်ကူညီမယ်")
    return "\n".join(lines)


def _points_progress(balance: float) -> str:
    """HTML progress message for a balance: bar, status line and, below the goal, plans."""
    # Use decimal arithmetic so a balance of 19.99 shows exactly 0.01 remaining.
    points = Decimal(str(balance))
    remaining = POINTS_GOAL - points
    percent = min(points, Decimal(POINTS_GOAL)) * 100 / POINTS_GOAL
    filled = int(percent // 10)
    bar = "🟩" * filled + "⬜" * (10 - filled)
    shown = _amount(points)
    if points <= POINTS_GOAL:
        shown += f"/{POINTS_GOAL}"
    summary = f"⭐ <b>သင့်ရဲ့ MMDT Points — {shown}</b>\n{bar} {_amount(percent)}%"

    if points == 0:
        return (
            f"🌱 <b>ပွိုင့်တွေ စတင်စုဆောင်းလိုက်ရအောင်!</b>\n\n{summary}\n\n"
            f"Membership သက်တမ်းတိုးဖို့ {POINTS_GOAL} ပွိုင့် လိုအပ်ပါတယ်။\n\n"
            "<b>ပွိုင့်တွေ ဘယ်လိုရနိုင်မလဲ?</b>\n"
            f"• Event တစ်ခု တက်ရောက်ရင် +{ATTENDANCE_POINTS} ပွိုင့်\n"
            f"• Facilitator အဖြစ် ပါဝင်ကူညီရင် +{FACILITATOR_POINTS} ပွိုင့်\n\n{REWARD_NOTE}"
        )
    if points > POINTS_GOAL:
        return (
            f"🌟 <b>ပါဝင်အားဖြည့်ပေးမှုအတွက် ကျေးဇူးတင်ပါတယ်!</b>\n\n{summary}\n\n"
            "✅ သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့် ပြည့်ပါပြီ။\n"
            f"🏆 သတ်မှတ်ချက်ထက် <b>{_amount(points - POINTS_GOAL)} ပွိုင့်</b> ပိုရရှိထားပါတယ်။\n\n"
            "MMDT Community ရဲ့ လှုပ်ရှားမှုတွေမှာ ဆက်လက်ပါဝင်ပေးဖို့ ဖိတ်ခေါ်ပါတယ်။"
        )
    if points == POINTS_GOAL:
        return (
            f"🎉 <b>ဂုဏ်ယူပါတယ်!</b>\n\n{summary}\n\n"
            "✅ Membership သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့် ပြည့်ပါပြီ။\n\n"
            "MMDT Community မှာ တက်တက်ကြွကြွ ပါဝင်ပေးတဲ့အတွက် ကျေးဇူးတင်ပါတယ်။"
        )

    needed = f"<b>{_amount(remaining)} ပွိုင့်</b>"
    if remaining <= ATTENDANCE_POINTS:
        return (
            f"🔥 <b>ပွိုင့်ပြည့်ဖို့ နည်းနည်းပဲ လိုပါတော့တယ်!</b>\n\n{summary}\n\n"
            f"သက်တမ်းတိုးဖို့ {needed} ပဲ လိုပါတော့တယ်။\n"
            f"{ATTENDANCE_POINTS} ပွိုင့်ရတဲ့ Event တစ်ခု တက်ရောက်လိုက်ရုံနဲ့ ပန်းတိုင်ရောက်နိုင်ပါပြီ။"
        )
    if remaining <= FACILITATOR_POINTS:
        status = f"ပန်းတိုင်နဲ့ နီးလာပါပြီ။ နောက်ထပ် {needed} ပဲ လိုပါတော့တယ်။"
    elif points >= POINTS_GOAL / 2:
        halfway = "ရောက်လာပါပြီ" if points == POINTS_GOAL / 2 else "ကျော်လာပါပြီ"
        status = f"လမ်းတစ်ဝက် {halfway}။ နောက်ထပ် {needed} လိုပါသေးတယ်။"
    else:
        status = f"သက်တမ်းတိုးဖို့ နောက်ထပ် {needed} လိုပါသေးတယ်။"
    return f"{summary}\n\n🎯 {status}\n\n{_plans(remaining)}\n\n{REWARD_NOTE}"


def events_link(url: str = DEFAULT_EVENTS_URL) -> str:
    """HTML anchor to the Events site; the URL is escaped for use inside an attribute."""
    return f'<a href="{html.escape(url, quote=True)}">{EVENTS_LINK_TEXT}</a>'


def points_reply_for(result: PointsResult, events_url: str = DEFAULT_EVENTS_URL) -> str:
    """My MMDT point reply text; only a found balance is HTML (with the Events link)."""
    if isinstance(result, PointsFound):
        return f"{_points_progress(result.points)}\n\n{events_link(events_url)}"
    if isinstance(result, NotRegistered):
        return NOT_REGISTERED
    if isinstance(result, NoPoints):
        return NO_POINTS
    return CANNOT_CONFIRM_POINTS  # Ambiguous: do not guess


def _short(text: str, kept: int = TITLE_KEPT) -> str:
    """Text from the site, cut to a safe length and escaped."""
    return html.escape(text if len(text) <= kept else text[:kept - 1] + "…")


def _burmese_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}၊ {day.day} {MONTHS[day.month - 1]} {day.year}"


def _burmese_fee(who: str, amount: str) -> str:
    amount = "အခမဲ့" if amount.lower() == "free" else amount.replace("MMK", "ကျပ်")
    return _short(f"{FEE_LABELS.get(who, who)} {amount}".strip())


def _event_block(number: int, event: Event, day: Optional[date]) -> str:
    lines = [f'<b>{number}. <a href="{html.escape(event.url, quote=True)}">'
             f"{_short(event.title)}</a></b>"]
    if day is not None:
        when = f"🗓 {_burmese_date(day)}"
        lines.append(f"{when} ({_short(event.time)})" if event.time else when)
    if event.weekly:
        lines.append("🔁 အပတ်စဉ် ကျင်းပပါတယ်")
    if event.fees:
        lines.append("💰 " + " / ".join(_burmese_fee(*fee) for fee in event.fees[:2]))
    if event.members_only:
        lines.append("🔒 MMDT အဖွဲ့ဝင်များအတွက်သာ")
    if event.status in EVENT_STATUS:
        lines.append(EVENT_STATUS[event.status])
    lines += [f"🙋 Volunteer: {_short(role.name, ROLE_KEPT)} <b>+{role.points} ပွိုင့်</b> "
              f"({role.places} နေရာ လိုပါသေးတယ်)" for role in event.roles[:MAX_ROLES]]
    return "\n".join(lines)


def _visible_length(text: str) -> int:
    """Length as Telegram counts it: UTF-16 units, without the HTML tags."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode("utf-16-le")) // 2


def _events_message(shown: Sequence[tuple[Optional[date], Event]], events_url: str) -> str:
    blocks = [_event_block(i, event, day) for i, (day, event) in enumerate(shown, 1)]
    notes = [TIME_NOTE]
    if any(event.roles for _, event in shown):
        notes.append(VOLUNTEER_NOTE)
    return "\n\n".join([EVENTS_TITLE, *blocks, "\n".join(notes), events_link(events_url)])


def events_reply_for(events: Sequence[Event], events_url: str = DEFAULT_EVENTS_URL,
                     now: Optional[datetime] = None) -> str:
    """Upcoming events as HTML, soonest first; events without a known date come last.
    The last ones are dropped if the message would be too long for Telegram."""
    now = now or datetime.now(MYANMAR_TIME)
    dated = [(event.next_session(now), event) for event in events]
    shown = [(day, event) for day, event in dated if day is not None or not event.sessions]
    shown.sort(key=lambda item: item[0] or date.max)
    shown = shown[:MAX_EVENTS]
    if not shown:
        return f"{NO_EVENTS}\n\n{events_link(events_url)}"
    text = _events_message(shown, events_url)
    while len(shown) > 1 and _visible_length(text) > MessageLimit.MAX_TEXT_LENGTH:
        shown.pop()
        text = _events_message(shown, events_url)
    return text


def _is_registered_group(context: ContextTypes.DEFAULT_TYPE, chat_id) -> bool:
    return chat_id in context.application.bot_data["allowed_groups"]


def _chat_kind(context: ContextTypes.DEFAULT_TYPE, chat) -> str:
    """'private', 'group' (registered group) or 'other' (anything we must not answer in)."""
    if chat is None:
        return "other"
    if chat.type == "private":
        return "private"
    if _is_registered_group(context, chat.id):
        return "group"
    return "other"


async def _events_text(context: ContextTypes.DEFAULT_TYPE) -> str:
    events_url = context.application.bot_data.get("events_url", DEFAULT_EVENTS_URL)
    try:
        events = await context.application.bot_data["events_directory"].upcoming()
        return events_reply_for(events, events_url)
    except EventsUnavailable:
        pass  # already logged where it happened
    except Exception as exc:
        log.error("events failed: %s", type(exc).__name__)
    return f"{EVENTS_UNAVAILABLE}\n\n{events_link(events_url)}"


async def _lookup_reply(
    context: ContextTypes.DEFAULT_TYPE, chat, user, action: str
) -> tuple[str, dict] | None:
    """Choose the same text and Telegram options for a command or a button tap.

    Returns None when the bot must stay silent (unregistered group or no sender).
    """
    kind = _chat_kind(context, chat)
    if kind == "other" or user is None:
        return None
    options: dict = {"reply_markup": keyboard(_events_on(context.application)) if kind == "private"
                     else None}
    html_options = {"parse_mode": ParseMode.HTML,
                    "link_preview_options": LinkPreviewOptions(is_disabled=True)}
    if action == EVENTS_CALLBACK:  # public information: no username or Sheet lookup needed
        return await _events_text(context), {**options, **html_options}
    if not user.username:
        return NOT_REGISTERED, options
    directory = context.application.bot_data["directory"]
    try:
        if action == POINTS_CALLBACK:
            result = await directory.lookup_points(user.username)
            events_url = context.application.bot_data.get("events_url", DEFAULT_EVENTS_URL)
            text = points_reply_for(result, events_url)
            if isinstance(result, PointsFound):
                options.update(html_options)
            return text, options
        return reply_for(await directory.lookup(user.username)), options
    except SourceUnavailable:
        return TRY_LATER, options
    except Exception as exc:  # never fall through to "not registered" on a fault
        log.error("lookup failed: %s", type(exc).__name__)
        return TRY_LATER, options


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    if _chat_kind(context, update.effective_chat) != "other" and update.effective_user is not None:
        sent = await message.reply_text(
            WELCOME, reply_markup=keyboard(_events_on(context.application)))
        _remember_requester(context, update.effective_chat, sent, message)


async def _command(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> None:
    message = update.message
    if message is None:
        return
    reply = await _lookup_reply(context, update.effective_chat, update.effective_user, action)
    if reply is not None:
        text, options = reply
        log.info("%s_lookup answered", action)
        await message.reply_text(text, **options)


async def expiry_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, EXPIRY_CALLBACK)


async def points_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, POINTS_CALLBACK)


async def events_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, EVENTS_CALLBACK)


def _member_id(message) -> Optional[int]:
    """Id of the one member who sent `message`, or None when it cannot be one person.

    Anonymous admins (GroupAnonymousBot), channels posting as themselves and Telegram's own
    service sender all show a shared id that never matches the real person tapping a button.
    """
    user_id = getattr(getattr(message, "from_user", None), "id", None)
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id in SHARED_SENDER_IDS:
        return None
    return user_id


def _remember_requester(context: ContextTypes.DEFAULT_TYPE, chat, sent, requester) -> None:
    """Record who asked for the buttons on `sent` (None = not one person, so unlocked)."""
    if chat is None or chat.type == "private" or sent is None:
        return
    known = context.application.bot_data.setdefault("button_requesters", OrderedDict())
    known[(chat.id, sent.message_id)] = _member_id(requester)
    while len(known) > REQUESTERS_KEPT:
        known.popitem(last=False)


def _is_other_members_button(context: ContextTypes.DEFAULT_TYPE, message, clicker) -> bool:
    """True when a group button belongs to another member's /start.

    The requester id saved when the bot sent the buttons is used. If there is none (for
    example after a restart), the sender of the replied-to /start is used instead. If no single
    member can be identified, the button is not locked.
    """
    if message.chat.type == "private" or clicker is None:
        return False
    known = context.application.bot_data.get("button_requesters", {})
    key = (message.chat.id, message.message_id)
    if key in known:
        requester_id = known[key]
    else:
        requester_id = _member_id(getattr(message, "reply_to_message", None))
    if requester_id is None:
        return False
    return clicker.id != requester_id


async def _callback(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> None:
    query = update.callback_query
    message = query.message
    accessible = message is not None and message.is_accessible
    if accessible:
        if (_chat_kind(context, message.chat) == "group"
                and _is_other_members_button(context, message, query.from_user)):
            # Private pop-up for the tapper only: no Sheet lookup and nothing posted in the group.
            await query.answer(BUTTON_NOT_YOURS, show_alert=True)
            return
    await query.answer()  # always clear the spinner; never put text in front of a group
    if not accessible:
        return
    # The username/id used always come from the sender; callback data is not used.
    reply = await _lookup_reply(context, message.chat, query.from_user, action)
    if reply is None:
        return
    text, options = reply
    log.info("%s_lookup answered", action)
    if message.chat.type != "private":
        # Never edit the shared message in a group: reply to the button instead.
        await message.reply_text(text, **options)
        return
    try:
        await query.edit_message_text(text, **options)
    except BadRequest as exc:  # e.g. "message is not modified" on a repeat tap
        log.info("edit skipped: %s", type(exc).__name__)


async def expiry_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _callback(update, context, EXPIRY_CALLBACK)


async def points_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _callback(update, context, POINTS_CALLBACK)


async def events_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _callback(update, context, EVENTS_CALLBACK)


async def guard_groups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs first for every update. Leaves and ignores any group that is not registered."""
    chat = update.effective_chat
    if chat is None or chat.type == "private":
        return
    if _is_registered_group(context, chat.id):
        return
    try:
        await context.bot.leave_chat(chat.id)
    except Exception as exc:
        log.error("leave failed: %s", type(exc).__name__)
    raise ApplicationHandlerStop


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Class name only: library error text can contain request URLs.
    log.error("handler error: %s", type(context.error).__name__)


def register(application: Application) -> None:
    application.add_handler(TypeHandler(Update, guard_groups), group=-1)
    chats = filters.ChatType.PRIVATE | filters.ChatType.GROUPS
    application.add_handler(CommandHandler("start", welcome, filters=chats))
    application.add_handler(CommandHandler("expiry", expiry_command, filters=chats))
    application.add_handler(CommandHandler("points", points_command, filters=chats))
    application.add_handler(
        CallbackQueryHandler(expiry_callback, pattern=f"^{EXPIRY_CALLBACK}$")
    )
    application.add_handler(
        CallbackQueryHandler(points_callback, pattern=f"^{POINTS_CALLBACK}$")
    )
    if _events_on(application):
        application.add_handler(CommandHandler("events", events_command, filters=chats))
        application.add_handler(
            CallbackQueryHandler(events_callback, pattern=f"^{EVENTS_CALLBACK}$")
        )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, welcome)
    )
    application.add_error_handler(on_error)
