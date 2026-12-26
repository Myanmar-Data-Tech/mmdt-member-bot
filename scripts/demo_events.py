#!/usr/bin/env python3
"""Print the /events reply for the example feed, or for a real one. No Telegram, no member data.

  python scripts/demo_events.py                            # docs/events-feed-example.xml
  python scripts/demo_events.py https://.../feed.xml       # a live feed
  add --html to print the exact HTML sent to Telegram
"""
import html
import pathlib
import re
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from events import MYANMAR_TIME, EventsUnavailable, feed_client, parse_feed  # noqa: E402
from handlers import EVENTS_UNAVAILABLE, events_reply_for  # noqa: E402

if __name__ == "__main__":
    urls = [arg for arg in sys.argv[1:] if arg != "--html"]
    try:
        if urls:
            reply = events_reply_for(feed_client(urls[0]).fetch())
        else:  # fixed date, so the example events never become past ones
            example = (ROOT / "docs" / "events-feed-example.xml").read_bytes()
            reply = events_reply_for(parse_feed(example, "https://events.example/feed.xml"),
                                     now=datetime(2027, 1, 1, tzinfo=MYANMAR_TIME))
    except EventsUnavailable as exc:
        reply = f"{EVENTS_UNAVAILABLE}\n({exc})"
    print(reply if "--html" in sys.argv else html.unescape(re.sub(r"<[^>]+>", "", reply)))
