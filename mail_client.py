"""Emails the admin team from a Gmail account. Off unless all three variables are set."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

_VARS = ("SMTP_USER", "SMTP_PASSWORD", "REPORT_EMAIL")


def configured() -> bool:
    return all(os.environ.get(name, "").strip() for name in _VARS)


def send(subject: str, body: str) -> None:
    user, password, to = (os.environ[name].strip() for name in _VARS)
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = user, to, subject
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15,
                          context=ssl.create_default_context()) as client:
        client.login(user, password)
        client.send_message(message)
