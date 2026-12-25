import logging
import sys


def setup_logging(level: str = "INFO") -> None:
    fmt = "%(asctime)s | %(levelname)-8s | %(name)-30s | %(message)s"
    logging.basicConfig(
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
        format=fmt,
        force=True,
    )
    for noisy in ("chromadb", "httpx", "httpcore", "urllib3", "selenium", "hpack"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
