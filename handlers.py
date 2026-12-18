"""Telegram handlers. Two actions: "My expiry" (/expiry) and "My MMDT point" (/points), each as a
command or a button. Replies contain only the asker's own date or points.

Safety choices:
- The username used for the lookup always comes from the Telegram sender
  (`query.from_user`), never from callback data. The callback data is a constant.
- Who may ask is decided by the Sheet (the sender's username in `tele_name`), not by
  Telegram group membership, so the bot needs no admin rights. Groups not in
  ALLOWED_GROUP_IDS are ignored and left (a plain id lookup, no Telegram call).
- Nothing about users (names, dates, ids) is logged.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import (
    ApplicationHandlerStop,
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from sheets import (Ambiguous, Found, NoDate, NoPoints, NotRegistered, PointsFound,
                    PointsResult, Result, SourceUnavailable)

log = logging.getLogger("mmdt_bot.handlers")

EXPIRY_CALLBACK = "expiry"
POINTS_CALLBACK = "points"


CANNOT_CONFIRM_POINTS = "Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
NO_POINTS ="Member Point ရှာမတွေ့ပါဘူးဗျာ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
WELCOME = "MMDT Member Bot လေးကနေကြိုဆိုပါတယ်။ နေကောင်းကျန်းမာရဲ့လားဗျာ။"
NOT_REGISTERED = "သင့်ရဲ့ telegram account နဲ့ membership ရှာလို့မတွေ့ပါဘူးဗျာ။Telegram Name Change ထားတာဆိုရင်တော့ပြောင်းတဲ့ Request တင်ရပါတယ်ဗျာ။ တင်ပြီးသားစစ်မရတာဆိုရင်တော့  Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
CANNOT_CONFIRM = "သင့် membership အတွက် expiry date ကိုမတွေ့လို့ပါဗျာ ။ Admin Team ကိုဆက်သွယ်ပေးပါဗျာ။"
POINTS_BELOW_GOAL = "နောက်တစ်ခေါက်သက်တမ်းတိုးဖိုးက ပွိုင့်၂၀ပြည့်မှရမှာနော် အတူတူကြိုးစားကြရအောင်လေဗျာ"
POINTS_GOAL = 20
TRY_LATER ="ကျွန်တော်နည်းနည်းအယ်ရာတက်နေလို့ ခနစောင့်ပြီးပြန်မေးပေးပါဗျာ။"
BUTTON_NOT_YOURS = "ဒီခလုတ်က တခြားသူရဲ့ /start အတွက်ပါဗျာ။ ကိုယ်တိုင်စစ်ချင်ရင် /start (သို့) /expiry, /points ကိုရိုက်ပေးပါဗျာ။"


def keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📅 My expiry", callback_data=EXPIRY_CALLBACK),
        InlineKeyboardButton("⭐ My MMDT point", callback_data=POINTS_CALLBACK),
    ]])


def reply_for(result: Result, today: Optional[date] = None) -> str:
    if isinstance(result, Found):
        verb = "expired" if result.expires < (today or date.today()) else "expires"
        return f"Your membership {verb} on {result.expires:%d-%b-%Y}."
    if isinstance(result, NotRegistered):
        return NOT_REGISTERED
    return CANNOT_CONFIRM  # NoDate and Ambiguous: do not guess


def points_reply_for(result: PointsResult) -> str:
    if isinstance(result, PointsFound):
        points = result.points
        shown = str(int(points)) if points.is_integer() else str(points)
        text = f"သင့်ရဲ့ MMDT {'point' if points == 1 else 'points'} က {shown} ဖြစ်ပါတယ်။"
        if points < POINTS_GOAL:
            text += f"\n\n{POINTS_BELOW_GOAL}"
        return text
    if isinstance(result, NotRegistered):
        return NOT_REGISTERED
    if isinstance(result, NoPoints):
        return NO_POINTS
    return CANNOT_CONFIRM_POINTS  # Ambiguous: do not guess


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


async def _lookup_text(context: ContextTypes.DEFAULT_TYPE, username, points: bool = False) -> str:
    if not username:
        return NOT_REGISTERED
    directory = context.application.bot_data["directory"]
    try:
        if points:
            return points_reply_for(await directory.lookup_points(username))
        return reply_for(await directory.lookup(username))
    except SourceUnavailable:
        return TRY_LATER
    except Exception as exc:  # never fall through to "not registered" on a fault
        log.error("lookup failed: %s", type(exc).__name__)
        return TRY_LATER


async def _text_for(update: Update, context: ContextTypes.DEFAULT_TYPE, chat, user, lookup: bool,
                    points: bool = False):
    """Text to send, or None to stay silent (unregistered groups, unknown chats)."""
    if _chat_kind(context, chat) == "other" or user is None:
        return None
    return await _lookup_text(context, user.username, points) if lookup else WELCOME


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    text = await _text_for(update, context, update.effective_chat, update.effective_user, False)
    if text is not None:
        await message.reply_text(text, reply_markup=keyboard() if text == WELCOME else None)


async def _command(update: Update, context: ContextTypes.DEFAULT_TYPE, points: bool) -> None:
    message = update.message
    if message is None:
        return
    text = await _text_for(update, context, update.effective_chat, update.effective_user, True,
                           points)
    if text is not None:
        log.info("points_lookup answered" if points else "expiry_lookup answered")
        await message.reply_text(text, reply_markup=keyboard() if _is_private_chat(message) else None)


async def expiry_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, False)


async def points_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _command(update, context, True)


def _is_private_chat(message) -> bool:
    return message.chat.type == "private"


def _is_wrong_group_clicker(message, clicker) -> bool:
    """True when a group button belongs to another user's /start message."""
    if message.chat.type == "private" or clicker is None:
        return False
    origin = getattr(message, "reply_to_message", None)
    requester = getattr(origin, "from_user", None)
    requester_id = getattr(requester, "id", None)
    if not isinstance(requester_id, int) or isinstance(requester_id, bool):
        return False
    return clicker.id != requester_id


async def _callback(update: Update, context: ContextTypes.DEFAULT_TYPE, points: bool) -> None:
    query = update.callback_query
    message = query.message
    if message is None:
        await query.answer()
        return
    if _chat_kind(context, message.chat) == "other":
        await query.answer()
        return
    if _is_wrong_group_clicker(message, query.from_user):
        await query.answer(BUTTON_NOT_YOURS, show_alert=True)
        return
    await query.answer()  # always clear the spinner; never put text in front of a group
    # The username/id used always come from the sender; callback data is not used.
    text = await _text_for(update, context, message.chat, query.from_user, True, points)
    if text is None:
        return
    log.info("points_lookup answered" if points else "expiry_lookup answered")
    if message.chat.type != "private":
        # Never edit the shared message in a group: reply to the button instead.
        await message.reply_text(text)
        return
    try:
        await query.edit_message_text(text, reply_markup=keyboard())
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
    application.add_handler(CommandHandler("start", welcome, filters=chats))
    application.add_handler(CommandHandler("expiry", expiry_command, filters=chats))
    application.add_handler(CommandHandler("points", points_command, filters=chats))
    application.add_handler(
        CallbackQueryHandler(expiry_callback, pattern=f"^{EXPIRY_CALLBACK}$")
    )
    application.add_handler(
        CallbackQueryHandler(points_callback, pattern=f"^{POINTS_CALLBACK}$")
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, welcome)
    )
    application.add_error_handler(on_error)
