import json
import pathlib

import pytest
from starlette.testclient import TestClient

import app as app_module
from config import DEFAULT_EVENTS_URL, Settings

SECRET = "test-secret-0123456789"
HEADERS = {"X-Telegram-Bot-Api-Secret-Token": SECRET, "Content-Type": "application/json"}


class FakeApplication:
    def __init__(self):
        self.bot = None
        self.bot_data = {}
        self.processed = []
        self.initialized = self.shut_down = False

    def add_handler(self, *a, **k): pass
    def add_error_handler(self, *a, **k): pass

    async def initialize(self): self.initialized = True
    async def shutdown(self): self.shut_down = True

    async def process_update(self, update):
        self.processed.append(update.update_id)


def update_json(update_id=1):
    return {"update_id": update_id,
            "message": {"message_id": 1, "date": 0, "chat": {"id": 5, "type": "private"},
                        "text": "hello"}}


@pytest.fixture
def parts():
    settings = Settings(bot_token="1:fake", webhook_secret=SECRET, sheet_id="S", sheet_gid=1,
                        max_body_bytes=2048)
    fake = FakeApplication()
    asgi = app_module.create_app(settings, application=fake, directory=object())
    with TestClient(asgi) as client:
        yield client, fake


def post(client, body=None, headers=HEADERS):
    data = json.dumps(body if body is not None else update_json()) if not isinstance(body, bytes) else body
    return client.post("/telegram", content=data, headers=headers)


def test_lifespan_initializes_and_shuts_down():
    fake = FakeApplication()
    settings = Settings("1:fake", SECRET, "S", 1)
    with TestClient(app_module.create_app(settings, application=fake, directory=object())):
        assert fake.initialized
    assert fake.shut_down


@pytest.mark.parametrize("headers", [
    {"Content-Type": "application/json"},
    {**HEADERS, "X-Telegram-Bot-Api-Secret-Token": "wrong"},
    {**HEADERS, "X-Telegram-Bot-Api-Secret-Token": ""},
    {**HEADERS, "X-Telegram-Bot-Api-Secret-Token": SECRET + "x"},
])
def test_403_without_correct_secret_header_and_nothing_processed(parts, headers):
    client, fake = parts
    assert post(client, headers=headers).status_code == 403
    assert fake.processed == []


def test_403_comes_before_parsing_the_body(parts):
    client, fake = parts
    r = client.post("/telegram", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 403  # not 400: the body was never looked at


def test_valid_update_is_processed_before_200(parts):
    client, fake = parts
    r = post(client, update_json(7))
    assert r.status_code == 200 and fake.processed == [7]


def test_duplicate_update_id_processed_once(parts):
    client, fake = parts
    assert post(client, update_json(9)).status_code == 200
    assert post(client, update_json(9)).status_code == 200
    assert post(client, update_json(10)).status_code == 200
    assert fake.processed == [9, 10]


def test_oversized_body_is_413(parts):
    client, fake = parts
    big = update_json()
    big["message"]["text"] = "x" * 5000
    assert post(client, big).status_code == 413
    assert fake.processed == []


def test_bad_content_type_and_bad_json(parts):
    client, fake = parts
    assert post(client, headers={**HEADERS, "Content-Type": "text/plain"}).status_code == 415
    assert post(client, b"{not json").status_code == 400
    assert post(client, b"[]").status_code == 400
    assert fake.processed == []


def test_handler_failure_still_returns_200(parts):
    client, fake = parts

    async def boom(update):
        raise RuntimeError("boom")

    fake.process_update = boom
    assert post(client, update_json(11)).status_code == 200


def test_only_post_telegram_exists(parts):
    client, _ = parts
    assert client.get("/telegram").status_code == 405
    assert client.post("/other", headers=HEADERS).status_code == 404


def test_app_never_registers_the_webhook():
    src = pathlib.Path(app_module.__file__).read_text().lower()
    assert "setwebhook" not in src and "set_webhook" not in src


@pytest.mark.parametrize("env,problem", [
    ({}, "TELEGRAM_BOT_TOKEN"),
    ({"TELEGRAM_BOT_TOKEN": "1:x", "TELEGRAM_WEBHOOK_SECRET": "short", "SHEET_ID": "s",
      "SHEET_GID": "1"}, "TELEGRAM_WEBHOOK_SECRET"),
    ({"TELEGRAM_BOT_TOKEN": "1:x", "TELEGRAM_WEBHOOK_SECRET": SECRET, "SHEET_ID": "s",
      "SHEET_GID": "abc"}, "SHEET_GID"),
])
def test_settings_validation_names_the_variable_but_not_values(monkeypatch, env, problem):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "SHEET_ID", "SHEET_GID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ALLOWED_GROUP_IDS", "-1001")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(RuntimeError) as err:
        Settings.from_env()
    assert problem in str(err.value) and SECRET not in str(err.value) and "1:x" not in str(err.value)


def _required_env(monkeypatch):
    for k, v in {"TELEGRAM_BOT_TOKEN": "1:x", "TELEGRAM_WEBHOOK_SECRET": SECRET,
                 "SHEET_ID": "s", "SHEET_GID": "1", "ALLOWED_GROUP_IDS": "-1001"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("EVENTS_URL", raising=False)
    monkeypatch.delenv("USERNAME_CHANGE_URL", raising=False)
    monkeypatch.delenv("USERNAME_GUIDE_URL", raising=False)


def test_events_url_defaults_and_can_be_overridden(monkeypatch):
    _required_env(monkeypatch)
    assert Settings.from_env().events_url == DEFAULT_EVENTS_URL
    monkeypatch.setenv("EVENTS_URL", "")
    assert Settings.from_env().events_url == DEFAULT_EVENTS_URL
    monkeypatch.setenv("EVENTS_URL", " https://events.example.test/ ")
    assert Settings.from_env().events_url == "https://events.example.test/"


def test_events_url_must_be_https(monkeypatch):
    _required_env(monkeypatch)
    monkeypatch.setenv("EVENTS_URL", "http://events.example.test/")
    with pytest.raises(RuntimeError, match="EVENTS_URL"):
        Settings.from_env()


@pytest.mark.parametrize("env_var", ["USERNAME_CHANGE_URL", "USERNAME_GUIDE_URL"])
@pytest.mark.parametrize("invalid_url", [
    "http://example.com/form",
    "https://",
    "not-a-url",
    "https://user@example.com/form",
    "https://user:pass@example.com/form",
    "https://@example.com/form",
    "https://example.com/@path",
    "https://example.com:abc/form",
    "https://example.com:0/form",
    "https://example.com:70000/form",
    "https://example.com:-1/form",
])
def test_optional_https_urls_reject_invalid_values(monkeypatch, env_var, invalid_url):
    _required_env(monkeypatch)
    monkeypatch.setenv(env_var, invalid_url)
    with pytest.raises(RuntimeError, match=env_var):
        Settings.from_env()


def test_username_change_url_defaults_and_can_be_overridden(monkeypatch):
    _required_env(monkeypatch)
    assert Settings.from_env().username_change_url == ""
    monkeypatch.setenv("USERNAME_CHANGE_URL", "")
    assert Settings.from_env().username_change_url == ""
    monkeypatch.setenv(
        "USERNAME_CHANGE_URL",
        " https://docs.google.com:8443/forms/d/e/test/viewform ",
    )
    assert (
        Settings.from_env().username_change_url
        == "https://docs.google.com:8443/forms/d/e/test/viewform"
    )


def test_username_guide_url_defaults_and_can_be_overridden(monkeypatch):
    _required_env(monkeypatch)
    assert Settings.from_env().username_guide_url == ""
    monkeypatch.setenv("USERNAME_GUIDE_URL", "")
    assert Settings.from_env().username_guide_url == ""
    monkeypatch.setenv("USERNAME_GUIDE_URL", " https://guide.example.test/telegram ")
    assert Settings.from_env().username_guide_url == "https://guide.example.test/telegram"


def test_create_app_stores_username_urls_in_bot_data():
    form_url = "https://docs.google.com/forms/d/e/test/viewform"
    guide_url = "https://guide.example.test/telegram"
    fake = FakeApplication()
    settings = Settings(
        "1:fake",
        SECRET,
        "S",
        1,
        username_change_url=form_url,
        username_guide_url=guide_url,
    )
    app_module.create_app(settings, application=fake, directory=object())
    assert fake.bot_data["username_change_url"] == form_url
    assert fake.bot_data["username_guide_url"] == guide_url
