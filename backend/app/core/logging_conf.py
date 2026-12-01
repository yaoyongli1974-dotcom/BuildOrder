import logging
import sys


def setup_logging() -> None:
    fmt = "%(asctime)s %(levelname)s %(name)s [rid=%(request_id)s] %(message)s"

    class RidFilter(logging.Filter):
        def filter(self, record):
            from app.core.context import get_request_id
            record.request_id = get_request_id()
            return True

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(fmt))
    handler.addFilter(RidFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
