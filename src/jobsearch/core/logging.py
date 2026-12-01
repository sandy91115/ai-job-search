import logging


class RedactingFormatter(logging.Formatter):
    def __init__(self, secret: str | None = None):
        super().__init__("%(levelname)s %(name)s: %(message)s")
        self.secret = secret

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        return message.replace(self.secret, "[REDACTED]") if self.secret else message


def configure_logging(level: str, secret: str | None = None) -> None:
    logger = logging.getLogger("jobsearch")
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter(secret))
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
