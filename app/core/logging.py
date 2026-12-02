import logging
import sys

from app.core.request_context import get_trace_id, get_user_id


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = get_trace_id()
        record.user_id = get_user_id()
        return True

# 用于初始化日志格式。
def setup_logging():
    logger = logging.getLogger()

    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)

    formatter = logging.Formatter(
        fmt=(
            "%(asctime)s | %(levelname)s | "
            "trace_id=%(trace_id)s | user_id=%(user_id)s | "
            "%(name)s:%(lineno)d | %(message)s"
        ),
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    handler.setFormatter(formatter)
    handler.addFilter(RequestContextFilter())

    logger.addHandler(handler)


# 每个模块都可以通过它拿到 logger
def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)