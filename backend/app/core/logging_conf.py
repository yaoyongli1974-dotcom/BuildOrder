import json
import logging
import re
import sys


SENSITIVE_KEY = (
    r"(?:password|passwd|pwd|secret(?:[_-]?key)?|token|api[_-]?key|authorization|"
    r"cookie|set-cookie|database_url|dsn|access[_-]?token|refresh[_-]?token|"
    r"bootstrap[_-]?token|aws_secret_access_key|s3_secret_key)"
)
SENSITIVE_RE = re.compile(
    rf"(?i)([A-Za-z0-9_-]*{SENSITIVE_KEY}[A-Za-z0-9_-]*)"
    rf"(\s*[\"']?\s*[:=]\s*[\"']?)([^\s\"',;}}]+)")
AUTH_HEADER_RE = re.compile(
    r"(?i)((?:authorization|proxy-authorization|cookie|set-cookie)\s*[\"']?\s*[:=]\s*)"
    r"([^\r\n,;}]+)")
BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._\-]+")
URL_USERINFO_RE = re.compile(r"(?i)(://[^:/@\s]+:)[^@\s]+(@)")


def redact(text: str) -> str:
    if not text:
        return text
    # 认证头/ Cookie 的值可能包含空格（如 Bearer 前缀），先整段抹除。
    text = AUTH_HEADER_RE.sub(lambda m: f"{m.group(1)}***", text)
    text = SENSITIVE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    text = BEARER_RE.sub(lambda m: f"{m.group(1)}***", text)
    # 数据库/对象存储 URL 中的 userinfo 密码。
    return URL_USERINFO_RE.sub(lambda m: f"{m.group(1)}***{m.group(2)}", text)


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
