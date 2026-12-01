import json
import logging
import re
import sys


SENSITIVE_RE = re.compile(
    r"(?i)\b(password|passwd|token|secret|authorization|api[_-]?key)\b\s*[=:]\s*[^\s,;]+")


def redact(text: str) -> str:
    return SENSITIVE_RE.sub(lambda m: f"{m.group(1)}=***", text)


class RidFilter(logging.Filter):
    def filter(self, record):
        from app.core.context import get_request_id
        record.request_id = get_request_id()
        return True


class TextFormatter(logging.Formatter):
    def format(self, record):
        base = super().format(record)
        return redact(base)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": redact(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> None:
    from app.core.config import settings
    handler = logging.StreamHandler(sys.stdout)
    if settings.LOG_FORMAT == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(TextFormatter(
            "%(asctime)s %(levelname)s %(name)s [rid=%(request_id)s] %(message)s"))
    handler.addFilter(RidFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
