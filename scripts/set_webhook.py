#!/usr/bin/env python3
"""Register, inspect or remove the Telegram webhook. Run by a human, never by the app.

  TELEGRAM_BOT_TOKEN=... TELEGRAM_WEBHOOK_SECRET=... python scripts/set_webhook.py set  https://SERVICE_URL/telegram
  TELEGRAM_BOT_TOKEN=... python scripts/set_webhook.py info
  TELEGRAM_BOT_TOKEN=... python scripts/set_webhook.py delete

Secrets come from the environment only. Nothing secret is printed; errors print the
exception class only, because request errors embed the URL that contains the token.
"""
import os
import sys

import requests

ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]


def call(token: str, method: str, payload: dict | None = None) -> dict:
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/{method}", json=payload or {}, timeout=15
        )
        data = resp.json()
    except Exception as exc:
        sys.exit(f"{method} failed: {type(exc).__name__}")
    if not data.get("ok"):
        sys.exit(f"{method} failed: {data.get('description', 'unknown error')}")
    return data["result"]


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in {"set", "info", "delete"}:
        sys.exit(__doc__)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")

    if argv[0] == "set":
        secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
        if len(argv) != 2 or not argv[1].startswith("https://") or not secret:
            sys.exit("usage: set https://SERVICE_URL/telegram (and TELEGRAM_WEBHOOK_SECRET)")
        call(token, "setWebhook", {
            "url": argv[1],
            "secret_token": secret,
            "allowed_updates": ALLOWED_UPDATES,
            "max_connections": 5,
            "drop_pending_updates": False,
        })
        print("webhook set")
    elif argv[0] == "delete":
        call(token, "deleteWebhook", {"drop_pending_updates": False})
        print("webhook deleted")
    info = call(token, "getWebhookInfo")
    print("url set:", bool(info.get("url")))
    print("pending updates:", info.get("pending_update_count"))
    print("last error:", info.get("last_error_message", "none"))


if __name__ == "__main__":
    main(sys.argv[1:])
