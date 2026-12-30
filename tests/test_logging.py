import io
import json
import logging

import logging_utils
from logging_utils import CloudRunJsonFormatter, setup_logging


def test_formatter_outputs_single_line_cloud_run_json():
    buf = io.StringIO()
    setup_logging(stream=buf)
    log = logging.getLogger("mmdt_bot.test")
    log.info("sheet refreshed: 10 usernames in 42ms")
    log.warning("expiry_lookup unavailable")
    log.error("process_update failed: RuntimeError")

    lines = buf.getvalue().splitlines()
    assert len(lines) == 3
    parsed = [json.loads(line) for line in lines]
    assert parsed == [
        {
            "severity": "INFO",
            "logger": "mmdt_bot.test",
            "message": "sheet refreshed: 10 usernames in 42ms",
        },
        {
            "severity": "WARNING",
            "logger": "mmdt_bot.test",
            "message": "expiry_lookup unavailable",
        },
        {
            "severity": "ERROR",
            "logger": "mmdt_bot.test",
            "message": "process_update failed: RuntimeError",
        },
    ]


def test_formatter_escapes_newlines_and_omits_exception_tracebacks():
    fmt = CloudRunJsonFormatter()
    try:
        raise RuntimeError("https://api.telegram.org/bot123:SECRET_TOKEN/sendMessage\nline2")
    except RuntimeError:
        record = logging.getLogger("mmdt_bot.test").makeRecord(
            name="mmdt_bot.test",
            level=logging.ERROR,
            fn="x.py",
            lno=1,
            msg="handler error: %s\ndetail",
            args=("RuntimeError",),
            exc_info=True,
        )
    out = fmt.format(record)
    assert "\n" not in out
    assert "SECRET_TOKEN" not in out
    assert json.loads(out) == {
        "severity": "ERROR",
        "logger": "mmdt_bot.test",
        "message": "handler error: RuntimeError\ndetail",
    }


def test_noisy_library_loggers_held_at_warning():
    setup_logging(stream=io.StringIO())
    for noisy in ("httpx", "httpcore", "telegram", "hpack", "urllib3", "google"):
        assert logging.getLogger(noisy).level == logging.WARNING
    assert hasattr(logging_utils, "CloudRunJsonFormatter")
