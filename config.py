"""Runtime settings, read from environment variables only. Never logged."""
from __future__ import annotations

import os
import re
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

log = logging.getLogger("mmdt_bot.config")

# Telegram allows A-Z a-z 0-9 _ - and 1-256 chars for the webhook secret token.
_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


DEFAULT_EVENTS_URL = "https://mmdt-events.istarvz.com/"


def optional_link(raw) -> str:
    """An optional button link: the stripped value, or "" (button hidden) when unset or invalid.

    Valid means `https://` with a host, no `@` (the deploy separator), no whitespace and only
    printable ASCII characters.
    """
    url = (raw or "").strip()
    if not url.isascii() or not url.isprintable() or "@" in url or " " in url:
        return ""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:  # e.g. an unbalanced [ in the host
        return ""
    if parts.scheme != "https" or not host:
        return ""
    return url


@dataclass(frozen=True)
class Settings:
    bot_token: str
    webhook_secret: str
    sheet_id: str
    sheet_gid: int
    allowed_group_ids: tuple = ()  # registered private groups; from_env guarantees non-empty
    cache_ttl: float = 60.0  # seconds a snapshot is served without refetching
    stale_max: float = 900.0  # seconds a stale snapshot may be served if refresh fails
    max_body_bytes: int = 64 * 1024
    events_url: str = DEFAULT_EVENTS_URL  # link shown under the points reply
    profile_lookup_url: str = ""  # optional /start button; "" hides it
    walking_steps_url: str = ""  # optional /start button; "" hides it

    @classmethod
    def from_env(cls) -> "Settings":
        required = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "SHEET_ID", "SHEET_GID",
                    "ALLOWED_GROUP_IDS")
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
        events_url = os.environ.get("EVENTS_URL", "").strip() or DEFAULT_EVENTS_URL
        if not events_url.startswith("https://"):
            raise RuntimeError("EVENTS_URL must be an https:// link")
        return cls(
            bot_token=os.environ["TELEGRAM_BOT_TOKEN"].strip(),
            webhook_secret=secret,
            sheet_id=os.environ["SHEET_ID"].strip(),
            sheet_gid=gid,
            allowed_group_ids=parse_group_ids(os.environ["ALLOWED_GROUP_IDS"]),
            events_url=events_url,
            profile_lookup_url=_link_setting("PROFILE_LOOKUP_URL"),
            walking_steps_url=_link_setting("WALKING_STEPS_URL"),
        )


def _link_setting(name: str) -> str:
    """Read an optional link setting; warn (name only, never the value) when it is rejected."""
    raw = os.environ.get(name, "")
    url = optional_link(raw)
    if raw.strip() and not url:
        log.warning("%s is set but is not a valid https:// link; its button is hidden", name)
    return url


def parse_group_ids(raw: str) -> tuple:
    """Comma-separated integer chat ids. Any empty or non-integer item fails startup.

    The message never echoes the value.
    """
    parts = [p.strip() for p in raw.split(",")]
    try:
        ids = tuple(int(p) for p in parts)  # int("") raises, so empty items are rejected
    except ValueError as exc:
        raise RuntimeError(
            "ALLOWED_GROUP_IDS must be comma-separated integer chat ids, with no empty items"
        ) from exc
    if not ids or len(set(ids)) != len(ids):
        raise RuntimeError("ALLOWED_GROUP_IDS must be non-empty and contain no duplicates")
    return ids
