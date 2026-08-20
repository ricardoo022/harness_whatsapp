"""Structured logging configuration with structlog.

Centralizes the project's logging configuration.
In dev, shows colored, readable (pretty) logs.
In prod (LOG_JSON=true), emits JSON for observability tooling.

Usage:
    from whatsapp_langchain.shared.observability import setup_logging

    setup_logging(log_level="info", json_output=False)

    # Then, in any module:
    import structlog
    logger = structlog.get_logger()
    logger.info("message_processed", phone="+55...", agent="rhawk")
"""

import logging
import sys

import structlog


def setup_logging(log_level: str = "info", json_output: bool = False) -> None:
    """Configures structlog for the project.

    Args:
        log_level: Log level (debug, info, warning, error). Default: "info".
        json_output: If True, emits JSON (for prod). If False, colored format (dev).
    """
    # Processors shared between dev and prod
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if json_output:
        # Prod: clean JSON for observability tooling
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
    else:
        # Dev: colored, readable format
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # Configures Python's standard logging to capture logs from external libs
    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level.upper())

    # Reduces noise from external libs
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
