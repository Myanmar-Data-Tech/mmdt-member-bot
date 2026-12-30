import json
import logging
import sys


class CloudRunJsonFormatter(logging.Formatter):
    """Single-line JSON on stdout so Cloud Run maps Python levels to Cloud Logging severity.

    Tracebacks are intentionally omitted: library exceptions can embed request URLs that
    contain the bot token.
    """

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "severity": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            },
            ensure_ascii=False,
        )


def setup_logging(stream=None) -> None:
    """JSON stdout logging (Cloud Run collects it and maps `severity`).

    Library loggers that print request URLs, which contain the bot token, are held at
    WARNING.
    """
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(CloudRunJsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for noisy in ("httpx", "httpcore", "telegram", "hpack", "urllib3", "google"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
