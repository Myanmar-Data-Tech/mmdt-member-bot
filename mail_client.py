"""Emails the admin team from a Gmail account. Off unless all three variables are set.

The only email is the Save my Telegram ID request. It holds the sender's Telegram details and
nothing from the Sheet.
"""
from __future__ import annotations

import html
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

_VARS = ("SMTP_USER", "SMTP_PASSWORD", "REPORT_EMAIL")
# Control, line-break and text-reordering characters, which could fake a header or a row.
_UNSAFE_CHARS = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]")
_BANGKOK = timezone(timedelta(hours=7))  # no daylight saving
_CELL = "padding:10px;border:1px solid #b9c4d0;text-align:left"


def configured() -> bool:
    return all(os.environ.get(name, "").strip() for name in _VARS)


def _clean(value) -> str:
    return " ".join(_UNSAFE_CHARS.sub(" ", value or "").split()) or "(none)"


def save_id_request(user, chat) -> tuple[str, str, str]:
    """Subject, plain text and HTML of the request. Both versions have the same rows."""
    title, username = "Save Telegram ID request", f"@{_clean(user.username)}"
    rows = [
        ("Telegram ID", str(user.id)),
        ("Username", username),
        ("Telegram name", _clean(user.full_name)),
        ("Sent from", "Private chat" if chat.type == "private" else f"Group: {_clean(chat.title)}"),
        ("Time", f"{datetime.now(_BANGKOK):%d-%b-%Y %H:%M} (Bangkok)"),
    ]
    text = "\n".join([title, "", *(f"{label}: {value}" for label, value in rows)])
    grid = "\n".join(
        f'<tr><th style="{_CELL};font-weight:normal">{label}</th>'
        f'<td style="{_CELL}{";font-weight:bold" if label == "Telegram ID" else ""}">'
        f"{html.escape(value)}</td></tr>" for label, value in rows)
    page = (f'<h1 style="font:bold 20px Arial,sans-serif">{title}</h1>\n<table style="border-collapse:'
            f'collapse;font:16px Arial,sans-serif;overflow-wrap:anywhere">\n{grid}\n</table>\n')
    return f"{title}: {username}", text, page


def send(subject: str, body: str, page: str) -> None:
    user, password, to = (os.environ[name].strip() for name in _VARS)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = user, to, subject
    message.set_content(body)
    message.add_alternative(page, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15,
                          context=ssl.create_default_context()) as client:
        client.login(user, password)
        client.send_message(message)
