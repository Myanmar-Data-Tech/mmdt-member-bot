"""Telegram handlers. One action: "My expiry" (/expiry or the button). Replies contain only the date.

Safety choices:
- The username used for the lookup always comes from the Telegram sender
  (`query.from_user`), never from callback data. The callback data is a constant.
- Only members of a registered group are answered (see membership.py). Non-members get a
  fixed refusal in DM and silence in groups. Groups not in ALLOWED_GROUP_IDS are left.
- Nothing about users (names, dates, ids) is logged.
"""
from __future__ import annotations

import logging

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

from sheets import Ambiguous, Found, NoDate, NotRegistered, Result, SourceUnavailable

log = logging.getLogger("mmdt_bot.handlers")

EXPIRY_CALLBACK = "expiry"

WELCOME = "Welcome to the MMDT Member Bot. Tap the button below to see when your membership expires."
NOT_REGISTERED = "Your Telegram name is not registered. Please reach out to the admin team."
CANNOT_CONFIRM = "We could not confirm your expiry date. Please reach out to the admin team."
TRY_LATER = "Sorry, we cannot check right now. Please try again later."
NOT_MEMBER = "This bot is for MMDT group members only."


def keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("📅 My expiry", callback_data=EXPIRY_CALLBACK)]]
    )


def reply_for(result: Result) -> str:
    if isinstance(result, Found):
        return f"Your membership expires on {result.expires:%d-%b-%Y}."
    if isinstance(result, NotRegistered):
        return NOT_REGISTERED
    return CANNOT_CONFIRM  # NoDate and Ambiguous: do not guess


def _chat_kind(context: ContextTypes.DEFAULT_TYPE, chat) -> str:
    """'private', 'group' (registered group) or 'other' (anything we must not answer in)."""
    if chat is None:
        return "other"
    if chat.type == "private":
        return "private"
    if context.application.bot_data["membership"].is_registered_group(chat.id):
        return "group"
    return "other"


async def _lookup_text(context: ContextTypes.DEFAULT_TYPE, username) -> str:
    if not username:
        return NOT_REGISTERED
    try:
        return reply_for(await context.application.bot_data["directory"].lookup(username))
    except SourceUnavailable:
        return TRY_LATER
    except Exception as exc:  # never fall through to "not registered" on a fault
        log.error("lookup failed: %s", type(exc).__name__)
        return TRY_LATER


async def _text_for(update: Update, context: ContextTypes.DEFAULT_TYPE, chat, user, lookup: bool):
    """Text to send, or None to stay silent (non-members in groups, unknown chats)."""
    kind = _chat_kind(context, chat)
    if kind == "other" or user is None:
        return None
    if not await context.application.bot_data["membership"].is_member(user.id):
        return NOT_MEMBER if kind == "private" else None
    return await _lookup_text(context, user.username) if lookup else WELCOME


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    text = await _text_for(update, context, update.effective_chat, update.effective_user, False)
    if text is not None:
        await message.reply_text(text, reply_markup=keyboard() if text == WELCOME else None)


async def expiry_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if message is None:
        return
    text = await _text_for(update, context, update.effective_chat, update.effective_user, True)
    if text is not None:
        log.info("expiry_lookup answered")
        await message.reply_text(text, reply_markup=keyboard() if _is_private_chat(message) else None)


def _is_private_chat(message) -> bool:
    return message.chat.type == "private"


async def expiry_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    message = query.message
    await query.answer()  # always clear the spinner; never put text in front of a group
    if message is None:
        return
    # The username/id used always come from the sender; callback data is not used.
    text = await _text_for(update, context, message.chat, query.from_user, True)
    if text is None:
        return
    log.info("expiry_lookup answered")
    if message.chat.type != "private":
        # Never edit the shared message in a group: reply to the button instead.
        await message.reply_text(text)
        return
    try:
        await query.edit_message_text(text, reply_markup=keyboard())
    except BadRequest as exc:  # e.g. "message is not modified" on a repeat tap
        log.info("edit skipped: %s", type(exc).__name__)


async def guard_groups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs first for every update. Leaves and ignores any group that is not registered."""
    chat = update.effective_chat
    if chat is None or chat.type == "private":
        return
    if context.application.bot_data["membership"].is_registered_group(chat.id):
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
    application.add_handler(
        CallbackQueryHandler(expiry_callback, pattern=f"^{EXPIRY_CALLBACK}$")
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, welcome)
    )
    application.add_error_handler(on_error)
