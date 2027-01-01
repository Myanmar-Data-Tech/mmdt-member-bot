"""/companion: a five-question quiz that reveals a Bitling. Private chats only.
Earlier answers travel in callback data and nothing is stored. After the quiz, the asker's own
points are looked up to pick the picture's growth stage."""
from __future__ import annotations

import logging
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, filters

from sheets import PointsFound

log = logging.getLogger("mmdt_bot.companions")
ART = Path(__file__).parent / "companion_art"
STAGES = ("Seed", "Sprout", "Grow", "Bloom")
PREFIX = "cq:"
TYPES = (
    ("🔍 The Curious", "You always want to know what is behind the next door."),
    ("🔧 The Inventor", "You turn ordinary things into useful ones."),
    ("🌙 The Dreamer", "You see what could exist before it does."),
    ("🧭 The Wanderer", "An unfamiliar path is an invitation to you."),
    ("🤝 The Companion", "You are happiest when nobody is left out."),
    ("👀 The Observer", "You notice the small things others miss."),
)
QUESTIONS = (
    ("A free evening. You would...",
     ("Read about something new", "Fix or build something", "Imagine a story",
      "Go somewhere new", "Call a friend", "Sit and people-watch")),
    ("In a team, you are the one who...",
     ("Asks why", "Makes it work", "Brings the wild idea",
      "Tries it first", "Checks on everyone", "Spots the mistake")),
    ("Pick something to carry.",
     ("A magnifying glass", "A tiny wrench", "A paper star",
      "A backpack", "A cup of tea to share", "A notebook")),
    ("How do you most like to contribute?",
     ("Sharing what I learn", "Building tools or code", "Suggesting new ideas",
      "Trying new activities", "Helping and facilitating", "Research and feedback")),
    ("At an MMDT event, you usually...",
     ("Ask questions", "Help fix tech problems", "Propose the next topic",
      "Join something new", "Welcome newcomers", "Listen and take notes")),
)


def result_index(answers: str) -> int:
    """Most chosen type; on a tie, the latest of the tied answers wins."""
    return max(map(int, reversed(answers)), key=lambda i: answers.count(str(i)))


def stage_for(points: float) -> int:
    return sum(points >= start for start in (5, 10, 20))


def screen(answers: str) -> tuple[str, InlineKeyboardMarkup]:
    if len(answers) < len(QUESTIONS):
        question, options = QUESTIONS[len(answers)]
        rows = [[InlineKeyboardButton(label, callback_data=f"{PREFIX}{answers}{i}")]
                for i, label in enumerate(options)]
        return f"{len(answers) + 1}/{len(QUESTIONS)}  {question}", InlineKeyboardMarkup(rows)
    name, story = TYPES[result_index(answers)]
    again = [[InlineKeyboardButton("Try again", callback_data=PREFIX)]]
    return (f"Your Bitling is {name}\n\n{story}\n\nGive it a name of your own!",
            InlineKeyboardMarkup(again))


async def companion_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message is None or update.effective_chat.type != "private":
        return
    text, markup = screen("")
    await update.message.reply_text(text, reply_markup=markup)


async def companion_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    message = query.message
    if message is None or not message.is_accessible or message.chat.type != "private":
        return
    text, markup = screen(query.data[len(PREFIX):])
    await query.edit_message_text(text, reply_markup=markup)
    answers = query.data[len(PREFIX):]
    if len(answers) == len(QUESTIONS) and query.from_user.username:
        await _send_picture(context, message, query.from_user.username, result_index(answers))


async def _send_picture(context, message, username: str, kind: int) -> None:
    """Picture of the asker's companion at their stage; skipped if no points are found."""
    try:
        result = await context.application.bot_data["directory"].lookup_points(username)
    except Exception as exc:
        log.warning("companion picture unavailable: %s", type(exc).__name__)
        return
    if not isinstance(result, PointsFound):
        return
    stage = stage_for(result.points)
    name = TYPES[kind][0].split(" ", 1)[1]
    slug = name.split()[-1].lower()
    await message.reply_photo(ART / f"{slug}_{stage}.png",
                              caption=f"{name}: {STAGES[stage]} stage")


def register(application: Application) -> None:
    application.add_handler(
        CommandHandler("companion", companion_command, filters=filters.ChatType.PRIVATE))
    application.add_handler(
        CallbackQueryHandler(companion_callback, pattern=rf"^{PREFIX}[0-5]{{0,5}}$"))
