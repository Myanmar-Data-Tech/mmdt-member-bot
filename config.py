"""Runtime settings, read from environment variables only. Never logged."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

# Telegram allows A-Z a-z 0-9 _ - and 1-256 chars for the webhook secret token.
_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    webhook_secret: str
    sheet_id: str
    sheet_gid: int
    cache_ttl: float = 60.0  # seconds a snapshot is served without refetching
    stale_max: float = 900.0  # seconds a stale snapshot may be served if refresh fails
    max_body_bytes: int = 64 * 1024

    @classmethod
    def from_env(cls) -> "Settings":
        required = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "SHEET_ID", "SHEET_GID")
        missing = [name for name in required if not os.environ.get(name, "").strip()]
        if missing:
            # Names only, never values.
            raise RuntimeError("Missing environment variables: " + ", ".join(missing))
        secret = os.environ["TELEGRAM_WEBHOOK_SECRET"].strip()
        if not _SECRET_RE.match(secret):
            raise RuntimeError(
                "TELEGRAM_WEBHOOK_SECRET must be 16-256 characters from A-Z a-z 0-9 _ -"
            )
        try:
            gid = int(os.environ["SHEET_GID"].strip())
        except ValueError as exc:
            raise RuntimeError("SHEET_GID must be an integer") from exc
        return cls(
            bot_token=os.environ["TELEGRAM_BOT_TOKEN"].strip(),
            webhook_secret=secret,
            sheet_id=os.environ["SHEET_ID"].strip(),
            sheet_gid=gid,
        )
