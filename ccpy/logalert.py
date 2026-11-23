import atexit
import json
import logging
import os
import queue
import time
import urllib.request
from logging.handlers import QueueHandler, QueueListener


class _Webhook(logging.Handler):
    def __init__(self, url):
        super().__init__(level=logging.ERROR)
        self.url = url
        self.last = {}
        self.skipped = 0
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))

    def emit(self, record):
        try:
            msg = self.format(record)
            if record.exc_info:
                msg += "\n" + self.formatter.formatException(record.exc_info)
            key, now = msg[:200], time.time()
            if now - self.last.get(key, 0) < 60:
                self.skipped += 1
                return
            self.last[key] = now
            extra = f" (+{self.skipped} repetidos)" if self.skipped else ""
            self.skipped = 0
            body = json.dumps({"content": f"```{msg[-1850:]}```{extra}"}).encode()
            req = urllib.request.Request(
                self.url,
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "iro-bot"},
            )
            urllib.request.urlopen(req, timeout=5)
        except Exception:
            pass


def setup():
    url = os.environ.get("LOG_WEBHOOK_URL")
    if not url:
        return
    q = queue.Queue(-1)
    listener = QueueListener(q, _Webhook(url))
    listener.start()
    atexit.register(listener.stop)
    logging.getLogger().addHandler(QueueHandler(q))