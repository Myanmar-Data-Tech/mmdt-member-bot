"""Runtime settings, read from environment variables only. Never logged."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urlparse

# Telegram allows A-Z a-z 0-9 _ - and 1-256 chars for the webhook secret token.
_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


DEFAULT_EVENTS_URL = "https://mmdt-events.istarvz.com/"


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
    username_change_url: str = ""
    username_guide_url: str = ""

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
        username_change_url = os.environ.get("USERNAME_CHANGE_URL", "").strip()
        if username_change_url:
            _validate_https_url("USERNAME_CHANGE_URL", username_change_url)
        username_guide_url = os.environ.get("USERNAME_GUIDE_URL", "").strip()
        if username_guide_url:
            _validate_https_url("USERNAME_GUIDE_URL", username_guide_url)
        return cls(
            bot_token=os.environ["TELEGRAM_BOT_TOKEN"].strip(),
            webhook_secret=secret,
            sheet_id=os.environ["SHEET_ID"].strip(),
            sheet_gid=gid,
            allowed_group_ids=parse_group_ids(os.environ["ALLOWED_GROUP_IDS"]),
            events_url=events_url,
            username_change_url=username_change_url,
            username_guide_url=username_guide_url,
        )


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


def _validate_https_url(name: str, url: str) -> str:
    """Validate an https:// URL: require a host, reject credentials, and check any port."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise RuntimeError(f"{name} must be a valid https:// URL")
    if "@" in url or parsed.username is not None or parsed.password is not None:
        raise RuntimeError(f"{name} must not contain '@'")
    try:
        port = parsed.port
    except ValueError as exc:
        raise RuntimeError(f"{name} has an invalid port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise RuntimeError(f"{name} has an invalid port")
    return url
