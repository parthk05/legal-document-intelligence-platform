"""Structured (JSON) logging.

Bind ids once, and every later log line in the same request or task carries them:

    bind_context(tenant_id=..., document_id=...)
    get_logger().info("stage_done", stage="extract")

Never log document text or secrets: logs are copied to more places than the database.
"""

import logging

import structlog


def configure_logging(level: str = "INFO") -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[level.upper()]
        ),
    )


def bind_context(**ids: str) -> None:
    structlog.contextvars.bind_contextvars(**ids)


def clear_context() -> None:
    """Call between requests or tasks so ids never leak from one tenant to the next."""
    structlog.contextvars.clear_contextvars()


def get_logger() -> structlog.typing.FilteringBoundLogger:
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger()
    return logger
