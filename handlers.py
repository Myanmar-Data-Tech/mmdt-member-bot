"""Telegram handlers. Two actions: "My expiry" (/expiry) and "My MMDT point" (/points), each as a
command or a button. Replies contain only the asker's own date or points.
/help is a fixed guide to the commands and never reads the Sheet. An unknown command in a
direct message gets the same guide.
/status shows both in one reply, in a direct message only.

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
from collections import OrderedDict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from math import ceil
from typing import Optional

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Update,
)
from telegram.constants import ParseMode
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

from config import DEFAULT_EVENTS_URL, optional_link
from sheets import (Ambiguous, Found, NoDate, NoPoints, NotRegistered, PointsFound,
                    PointsResult, Result, SourceUnavailable)

log = logging.getLogger("mmdt_bot.handlers")

# Sender ids that are not one person: GroupAnonymousBot (anonymous admin), the channel bot
# (a channel posting as itself) and Telegram's service account (linked-channel posts).
SHARED_SENDER_IDS = frozenset({1087968824, 136817688, 777000})
REQUESTERS_KEPT = 5000  # newest group /start replies whose requester is remembered

EXPIRY_CALLBACK = "expiry"
POINTS_CALLBACK = "points"

# Link buttons on the private /start reply; the URLs come from settings (PROFILE_LOOKUP_URL,
# WALKING_STEPS_URL) and a button is left out when its setting is empty or invalid.
PROFILE_LOOKUP_LABEL = "🔍 Lookup/Update Profile"
WALKING_STEPS_LABEL = "🚶 Fill Walking Steps"

# Reply texts. CANNOT_CONFIRM_POINTS (ambiguous rows) and NO_POINTS currently share wording.
CANNOT_CONFIRM_POINTS = "Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
NO_POINTS = "Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
WELCOME = "MMDT Member Bot လေးကနေကြိုဆိုပါတယ်။ နေကောင်းကျန်းမာရဲ့လားဗျာ။"
NOT_REGISTERED = "သင့်ရဲ့ telegram account နဲ့ membership ရှာလို့မတွေ့ပါဘူးဗျာ။Telegram Name Change ထားတာဆိုရင်တော့ပြောင်းတဲ့ Request တင်ရပါတယ်ဗျာ။ တင်ပြီးသားစစ်မရတာဆိုရင်တော့  Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
CANNOT_CONFIRM = "သင့် membership အတွက် expiry date ကိုမတွေ့လို့ပါဗျာ ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
EXPIRY_TITLE = "📅 သင့်ရဲ့ MMDT Membership"
# Where to see points. /points comes early: further along, phones can wrap it after the slash.
RENEW_WITH_POINTS = (  # groups: no buttons under the reply
    "💡 ပွိုင့်ကိုကြည့်ဖို့ /points ကို chat မှ ခေါ်ပြီး "
    "သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့်ကို ကြည့်နိုင်ပါတယ်ဗျာ။"
)
RENEW_WITH_BUTTON_OR_POINTS = (  # direct messages: buttons under the reply
    "💡 ပွိုင့်ကိုကြည့်ဖို့ /points ကို chat မှ ခေါ်ပြီးဖြစ်စေ ဒါမှမဟုတ် "
    "⭐ My MMDT point ခလုတ်ကို နှိပ်ပြီးဖြစ်စေ သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့်ကို ကြည့်နိုင်ပါတယ်ဗျာ။"
)
RENEW_WITH_ADMIN = "သက်တမ်းတိုးချင်ရင် Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
ENDING_SOON_DAYS = (
    30  # from this many days left, /expiry points to /points and /status warns
)
MYANMAR_TIME = timezone(timedelta(hours=6, minutes=30))  # no daylight saving
# Points rules: balance needed for renewal, and what each kind of event is worth.
POINTS_GOAL = 20
ATTENDANCE_POINTS = 1
FACILITATOR_POINTS = 5
REWARD_NOTE = "💡 ရရှိနိုင်တဲ့ ပွိုင့်တွေက Event အလိုက် ကွာခြားနိုင်ပါတယ်။"
EVENTS_LINK_TEXT = "📅 MMDT Events တွေ ကြည့်မယ်"
# Private pop-up for a member who taps a button on another member's group /start reply.
BUTTON_NOT_YOURS = "ဒီခလုတ်က တခြားသူရဲ့ /start အတွက်ပါဗျာ။ ကိုယ်တိုင်စစ်ချင်ရင် /start (သို့) /expiry, /points ကိုရိုက်ပေးပါဗျာ။"
# /status in a group: date and points together are only shown in a direct message.
STATUS_IN_DM = "Membership အခြေအနေ အပြည့်အစုံကို Direct Message မှာပဲ ပြပေးပါတယ်ဗျာ။ Bot ကို DM ဖွင့်ပြီး /status ရိုက်ပေးပါဗျာ။"
OPEN_DM_TEXT = "💬 DM ဖွင့်မယ်"
TRY_LATER = "ကျွန်တော်နည်းနည်းအယ်ရာတက်နေလို့ ခနစောင့်ပြီးပြန်မေးပေးပါဗျာ။"
# Plain text: Telegram turns the commands into tappable links by itself.
HELP = (
    "🤖 MMDT Member Bot အသုံးပြုနည်း\n\n"
    "/expiry – Membership ကုန်ဆုံးမယ့်ရက် ကြည့်မယ်\n"
    "/points – ရရှိထားတဲ့ MMDT Points ကြည့်မယ်\n"
    "/status – သက်တမ်းကုန်ရက်နဲ့ Points ကို တစ်ခါတည်း ကြည့်မယ် (DM မှာသာ)\n"
    "/start – Bot ကို စတင်အသုံးပြုမယ်\n"
    "/help – အသုံးပြုနည်း ပြန်ကြည့်မယ်\n\n"
    "ℹ️ ကိုယ့် Telegram username နဲ့ ရှာပေးတာဖြစ်လို့ ကိုယ့်အချက်အလက်ကိုပဲ ကြည့်လို့ရပါတယ်ဗျာ။\n\n"
    "❓ ရှာမတွေ့ရင် (သို့) username ပြောင်းထားရင် Admin Team ကို ဆက်သွယ်ပေးပါဗျာ။"
)
# Shown above HELP in a direct message; what the member typed is never repeated back.
UNKNOWN_COMMAND = "🤔 ဒီ command ကို ကျွန်တော် မသိသေးပါဘူးဗျာ။ အောက်က command တွေကို သုံးကြည့်ပေးပါဗျာ။"


def keyboard() -> InlineKeyboardMarkup:
    """The two member buttons; callback data is constant and carries no user data."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📅 My expiry", callback_data=EXPIRY_CALLBACK),
                InlineKeyboardButton("⭐ My MMDT point", callback_data=POINTS_CALLBACK),
            ]
        ]
    )


def start_keyboard(profile_lookup_url: str = "", walking_steps_url: str = "") -> InlineKeyboardMarkup:
    """keyboard() plus a row of link buttons; each link is shown only when its setting is valid."""
    rows = list(keyboard().inline_keyboard)
    links = []
    if optional_link(profile_lookup_url):
        links.append(InlineKeyboardButton(PROFILE_LOOKUP_LABEL, url=optional_link(profile_lookup_url)))
    if optional_link(walking_steps_url):
        links.append(InlineKeyboardButton(WALKING_STEPS_LABEL, url=optional_link(walking_steps_url)))
    if links:
        rows.append(links)
    return InlineKeyboardMarkup(rows)


def myanmar_today(now: Optional[datetime] = None) -> date:
    """Today's date in Myanmar; the server clock runs on UTC, 6.5 hours behind."""
    return (now or datetime.now(timezone.utc)).astimezone(MYANMAR_TIME).date()


def _expiry_status(expires: date, today: date, buttons: bool) -> str:
    """Plain-text expiry message; the last day itself still counts as a member day."""
    days_left = (expires - today).days
    shown = f"{expires:%d-%b-%Y}"
    renew_tip = RENEW_WITH_BUTTON_OR_POINTS if buttons else RENEW_WITH_POINTS
    if days_left < 0:
        return f"{EXPIRY_TITLE}\n\n❌ {shown} မှာ သက်တမ်းကုန်သွားပါပြီ။\n\n{RENEW_WITH_ADMIN}"
    if days_left == 0:
        return f"{EXPIRY_TITLE}\n\n⚠️ ဒီနေ့ ({shown}) သက်တမ်းကုန်ပါမယ်။\n\n{renew_tip}"
    if days_left <= ENDING_SOON_DAYS:
        return (
            f"{EXPIRY_TITLE}\n\n⚠️ {shown} အထိပဲ သက်တမ်းရှိပါတော့တယ်။\n"
            f"⏳ {days_left} ရက်ပဲ ကျန်ပါတော့တယ်။\n\n{renew_tip}"
        )
    return (
        f"{EXPIRY_TITLE}\n\n✅ {shown} အထိ သက်တမ်းရှိပါတယ်။\n"
        f"⏳ {days_left} ရက် ကျန်ပါသေးတယ်ဗျာ။"
    )


def reply_for(
    result: Result, today: Optional[date] = None, buttons: bool = False
) -> str:
    """Expiry reply text for a lookup result; `buttons` says if the two buttons are shown."""
    if isinstance(result, Found):
        return _expiry_status(result.expires, today or myanmar_today(), buttons)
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


def _status_expiry_line(result: Result, today: date) -> str:
    """Expiry line of /status: the date and how many days are left or have passed."""
    if not isinstance(result, Found):
        return "📅 သက်တမ်းကုန်ရက်: ရှာမတွေ့ပါ"
    days = (result.expires - today).days
    if days < 0:
        icon, note = "❌", f"သက်တမ်းကုန်ပြီး {-days} ရက် ရှိပါပြီ"
    elif days == 0:
        icon, note = "⚠️", "ဒီနေ့ နောက်ဆုံးရက်ပါ"
    else:
        icon, note = "⚠️" if days <= ENDING_SOON_DAYS else "📅", f"{days} ရက် ကျန်"
    return f"{icon} သက်တမ်းကုန်ရက်: {result.expires:%d-%b-%Y} ({note})"


def status_reply_for(
    expiry: Result, points: PointsResult, today: Optional[date] = None
) -> str:
    """/status reply; HTML unless NOT_REGISTERED. An unconfirmed value is said so, never guessed."""
    if isinstance(expiry, NotRegistered) or isinstance(points, NotRegistered):
        return NOT_REGISTERED
    lines = [
        "📋 <b>သင့်ရဲ့ Membership အခြေအနေ</b>",
        "",
        _status_expiry_line(expiry, today or myanmar_today()),
    ]
    if isinstance(points, PointsFound):
        balance = Decimal(str(points.points))
        remaining = POINTS_GOAL - balance
        goal = f"/{POINTS_GOAL}" if remaining >= 0 else ""
        lines.append(f"⭐ Points: {_amount(balance)}{goal}")
        if remaining > 0:
            lines.append(
                f"🎯 သက်တမ်းတိုးဖို့ <b>{_amount(remaining)} ပွိုင့်</b> လိုပါသေးတယ်။"
            )
        else:
            lines.append("✅ သက်တမ်းတိုးဖို့ လိုအပ်တဲ့ ပွိုင့် ပြည့်ပါပြီ။")
    else:
        lines.append("⭐ Points: ရှာမတွေ့ပါ")
    if not (isinstance(expiry, Found) and isinstance(points, PointsFound)):
        lines += ["", "ရှာမတွေ့တဲ့ အချက်အလက်အတွက် Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"]
    return "\n".join(lines)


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


async def _lookup_reply(
    context: ContextTypes.DEFAULT_TYPE, chat, user, points: bool
) -> tuple[str, dict] | None:
    """Choose the same text and Telegram options for a command or a button tap.

    Returns None when the bot must stay silent (unregistered group or no sender).
    """
    kind = _chat_kind(context, chat)
    if kind == "other" or user is None:
        return None
    options: dict = {"reply_markup": keyboard() if kind == "private" else None}
    if not user.username:
        return NOT_REGISTERED, options
    directory = context.application.bot_data["directory"]
    try:
        if points:
            result = await directory.lookup_points(user.username)
            events_url = context.application.bot_data.get(
                "events_url", DEFAULT_EVENTS_URL
            )
            text = points_reply_for(result, events_url)
            if isinstance(result, PointsFound):
                options.update(
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            return text, options
        result = await directory.lookup(user.username)
        return reply_for(result, buttons=kind == "private"), options
    except SourceUnavailable:
        return TRY_LATER, options
    except Exception as exc:  # never fall through to "not registered" on a fault
        log.error("lookup failed: %s", type(exc).__name__)
        return TRY_LATER, options


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    kind = _chat_kind(context, update.effective_chat)
    if kind != "other" and update.effective_user is not None:
        text = message.text
        is_command = isinstance(text, str) and text.startswith("/")  # plain text also lands here
        if kind == "private" and is_command:  # link buttons: private /start only
            bot_data = context.application.bot_data
            markup = start_keyboard(
                bot_data.get("profile_lookup_url", ""), bot_data.get("walking_steps_url", "")
            )
        else:
            markup = keyboard()
        sent = await message.reply_text(WELCOME, reply_markup=markup)
        _remember_requester(context, update.effective_chat, sent, message)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fixed guide to the commands: no Sheet lookup, so people not in the Sheet can use it."""
    message = update.message
    if message is None:
        return
    kind = _chat_kind(context, update.effective_chat)
    if kind == "other":
        return
    # Like /expiry and /points: buttons only in a direct message.
    await message.reply_text(
        HELP, reply_markup=keyboard() if kind == "private" else None
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Answer a mistyped command with the guide. Direct messages only, no Sheet lookup."""
    message = update.message
    if message is None or _chat_kind(context, update.effective_chat) != "private":
        return
    await message.reply_text(f"{UNKNOWN_COMMAND}\n\n{HELP}", reply_markup=keyboard())


def _log_lookup(points: bool, text: str) -> None:
    """Log lookup completion without member state; warn when a fault returned TRY_LATER."""
    kind = "points_lookup" if points else "expiry_lookup"
    if text == TRY_LATER:
        log.warning("%s unavailable", kind)
    else:
        log.info("%s answered", kind)


async def _command(
    update: Update, context: ContextTypes.DEFAULT_TYPE, points: bool
) -> None:
    message = update.message
    if message is None:
        return
    reply = await _lookup_reply(
        context, update.effective_chat, update.effective_user, points
    )
    if reply is not None:
        text, options = reply
        _log_lookup(points, text)
        await message.reply_text(text, **options)


async def expiry_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, False)


async def points_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, True)


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Expiry and points in one reply, in a direct message only; groups get a pointer to the DM."""
    message, user = update.message, update.effective_user
    kind = _chat_kind(context, update.effective_chat)
    if message is None or user is None or kind == "other":
        return
    if kind == "group":  # no Sheet lookup and no member data in the group
        button = InlineKeyboardButton(
            OPEN_DM_TEXT, url=f"https://t.me/{context.bot.username}"
        )
        await message.reply_text(
            STATUS_IN_DM, reply_markup=InlineKeyboardMarkup([[button]])
        )
        return
    text = NOT_REGISTERED
    if user.username:
        directory = context.application.bot_data["directory"]
        try:
            text = status_reply_for(
                await directory.lookup(user.username),
                await directory.lookup_points(user.username),
            )
        except SourceUnavailable:
            text = TRY_LATER
        except Exception as exc:  # never fall through to "not registered" on a fault
            log.error("lookup failed: %s", type(exc).__name__)
            text = TRY_LATER
    log.info("status_lookup answered")
    # Only the real status reply is HTML; the fixed texts are sent as plain text.
    parse_mode = None if text in (NOT_REGISTERED, TRY_LATER) else ParseMode.HTML
    await message.reply_text(text, reply_markup=keyboard(), parse_mode=parse_mode)


def _member_id(message) -> Optional[int]:
    """Id of the one member who sent `message`, or None when it cannot be one person.

    Anonymous admins (GroupAnonymousBot), channels posting as themselves and Telegram's own
    service sender all show a shared id that never matches the real person tapping a button.
    """
    user_id = getattr(getattr(message, "from_user", None), "id", None)
    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id in SHARED_SENDER_IDS
    ):
        return None
    return user_id


def _remember_requester(
    context: ContextTypes.DEFAULT_TYPE, chat, sent, requester
) -> None:
    """Record who asked for the buttons on `sent` (None = not one person, so unlocked)."""
    if chat is None or chat.type == "private" or sent is None:
        return
    known = context.application.bot_data.setdefault("button_requesters", OrderedDict())
    known[(chat.id, sent.message_id)] = _member_id(requester)
    while len(known) > REQUESTERS_KEPT:
        known.popitem(last=False)


def _is_other_members_button(
    context: ContextTypes.DEFAULT_TYPE, message, clicker
) -> bool:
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


async def _callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE, points: bool
) -> None:
    query = update.callback_query
    message = query.message
    accessible = message is not None and message.is_accessible
    if accessible:
        if _chat_kind(context, message.chat) == "group" and _is_other_members_button(
            context, message, query.from_user
        ):
            # Private pop-up for the tapper only: no Sheet lookup and nothing posted in the group.
            await query.answer(BUTTON_NOT_YOURS, show_alert=True)
            return
    await query.answer()  # always clear the spinner; never put text in front of a group
    if not accessible:
        return
    # The username/id used always come from the sender; callback data is not used.
    reply = await _lookup_reply(context, message.chat, query.from_user, points)
    if reply is None:
        return
    text, options = reply
    _log_lookup(points, text)
    if message.chat.type != "private":
        # Never edit the shared message in a group: reply to the button instead.
        await message.reply_text(text, **options)
        return
    try:
        await query.edit_message_text(text, **options)
    except BadRequest as exc:  # e.g. "message is not modified" on a repeat tap
        log.info("edit skipped: %s", type(exc).__name__)


async def expiry_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _callback(update, context, False)


async def points_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _callback(update, context, True)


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
    application.add_handler(CommandHandler("help", help_command, filters=chats))
    application.add_handler(CommandHandler("start", welcome, filters=chats))
    application.add_handler(CommandHandler("expiry", expiry_command, filters=chats))
    application.add_handler(CommandHandler("points", points_command, filters=chats))
    application.add_handler(CommandHandler("status", status_command, filters=chats))
    application.add_handler(
        CallbackQueryHandler(expiry_callback, pattern=f"^{EXPIRY_CALLBACK}$")
    )
    application.add_handler(
        CallbackQueryHandler(points_callback, pattern=f"^{POINTS_CALLBACK}$")
    )
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, welcome
        )
    )
    # After every CommandHandler: only commands none of them took get here. Groups stay silent,
    # because a command there may be meant for another bot.
    application.add_handler(
        MessageHandler(filters.COMMAND & filters.ChatType.PRIVATE, unknown_command)
    )
    application.add_error_handler(on_error)
