"""Telegram handlers. One action: "My expiry". Replies contain only the expiry date.

Safety choices:
- The username used for the lookup always comes from the Telegram sender
  (`query.from_user`), never from callback data. The callback data is a constant.
- Everything works in private chats only; in groups the bot stays silent (messages) or
  refuses (buttons) so a date is never posted where others can read it.
- Nothing about users (names, dates, ids) is logged.
"""
from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from sheets import Ambiguous, Found, NoDate, NotRegistered, Result, SourceUnavailable

log = logging.getLogger("mmdt_bot.handlers")

EXPIRY_CALLBACK = "expiry"

WELCOME = "Welcome to the MMDT Member Bot. Tap the button below to see when your membership expires."
NOT_REGISTERED = "Your Telegram name is not registered. Please reach out to the admin team."
CANNOT_CONFIRM = "We could not confirm your expiry date. Please reach out to the admin team."
TRY_LATER = "Sorry, we cannot check right now. Please try again later."
PRIVATE_ONLY = "Please use this bot in a private chat."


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


def _is_private(update: Update) -> bool:
    chat = update.effective_chat
    return chat is not None and chat.type == "private"


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or not _is_private(update):
        return
    await update.message.reply_text(WELCOME, reply_markup=keyboard())


async def expiry_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    message = query.message
    if message is None or message.chat.type != "private":
        await query.answer(PRIVATE_ONLY, show_alert=True)
        return
    await query.answer()

    username = query.from_user.username  # sender only; callback data is not used
    if not username:
        text = NOT_REGISTERED
    else:
        try:
            text = reply_for(await context.application.bot_data["directory"].lookup(username))
        except SourceUnavailable:
            text = TRY_LATER
        except Exception as exc:  # never fall through to "not registered" on a fault
            log.error("lookup failed: %s", type(exc).__name__)
            text = TRY_LATER
    log.info("expiry_lookup answered")
    try:
        await query.edit_message_text(text, reply_markup=keyboard())
    except BadRequest as exc:  # e.g. "message is not modified" on a repeat tap
        log.info("edit skipped: %s", type(exc).__name__)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Class name only: library error text can contain request URLs.
    log.error("handler error: %s", type(context.error).__name__)


def register(application: Application) -> None:
    application.add_handler(CommandHandler("start", welcome, filters=filters.ChatType.PRIVATE))
    application.add_handler(
        CallbackQueryHandler(expiry_callback, pattern=f"^{EXPIRY_CALLBACK}$")
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, welcome)
    )
    application.add_error_handler(on_error)
