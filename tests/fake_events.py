"""Made-up events feeds and a fake web session."""
import io

BASE = "https://events.example/"
FEED = "https://events.example/feed.xml"
NS = "https://mmdt-events.istarvz.com/ns/events"


def item(title="Fake Club", link=BASE + "events/5", extra=""):
    return f"<item><title>{title}</title><link>{link}</link>{extra}</item>"


def feed(*items):
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:mmdt="{NS}">'
            f'<channel><title>EventHub</title>{"".join(items)}</channel></rss>')


class FakeBody(io.BytesIO):
    """Like a urllib3 body: read1 returns what has arrived. `on_read` runs before each read."""

    def __init__(self, content, on_read=None, step=65536):
        super().__init__(content)
        self._on_read, self._step = on_read, step

    def read1(self, amt=-1, decode_content=None):
        assert decode_content is True
        if self._on_read:
            self._on_read()
        return super().read1(self._step)


class FakeResponse:
    def __init__(self, text, status_code=200, on_read=None, step=65536):
        self.status_code, self.closed = status_code, False
        self.raw = FakeBody(text.encode(), on_read, step)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True


class FakeFeedSession:
    """Serves `page` for the feed URL; None is a 404 and an exception value is raised."""

    def __init__(self, page, status=200, **body):
        self.page, self.calls, self.status, self.body = page, 0, status, body
        self.timeout = self.response = None

    def get(self, url, timeout=None, allow_redirects=True, stream=False):
        assert timeout is not None and allow_redirects is False and stream is True
        assert url == FEED
        self.calls += 1
        self.timeout = timeout
        if isinstance(self.page, Exception):
            raise self.page
        self.response = (FakeResponse(self.page, self.status, **self.body) if self.page is not None
                         else FakeResponse("missing", 404))
        return self.response
