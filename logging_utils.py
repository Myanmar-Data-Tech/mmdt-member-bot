import logging
import sys


def setup_logging() -> None:
    """stdout only (Cloud Run collects it). Library loggers that print request URLs,
    which contain the bot token, are held at WARNING."""
    logging.basicConfig(
        stream=sys.stdout,
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        force=True,
    )
    for noisy in ("httpx", "httpcore", "telegram", "hpack", "urllib3", "google"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
