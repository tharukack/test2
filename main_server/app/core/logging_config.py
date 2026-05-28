import logging
import os

import colorlog


def resolve_log_level(level=None) -> int:
    if isinstance(level, int):
        return level

    configured = level or os.getenv("LOG_LEVEL")
    if not configured:
        env = os.getenv("ENV", "dev").lower()
        configured = "WARNING" if env == "prod" else "INFO"

    resolved = logging.getLevelName(str(configured).upper())
    if isinstance(resolved, int):
        return resolved
    return logging.INFO


def _make_handler() -> logging.Handler:
    handler = colorlog.StreamHandler()
    formatter = colorlog.ColoredFormatter(
        "%(log_color)s[%(asctime)s] %(levelname)s%(reset)s "
        "%(cyan)s%(name)s:%(reset)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        log_colors={
            "DEBUG": "cyan",
            "INFO": "green",
            "WARNING": "yellow",
            "ERROR": "red",
            "CRITICAL": "bold_red",
        },
    )
    handler.setFormatter(formatter)
    return handler


def _replace_handlers(logger: logging.Logger, handler: logging.Handler) -> None:
    while logger.handlers:
        logger.handlers.pop()
    logger.addHandler(handler)


def setup_logging(level=None) -> int:
    resolved_level = resolve_log_level(level)

    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)
    _replace_handlers(root_logger, _make_handler())

    app_logger = logging.getLogger("app")
    app_logger.setLevel(resolved_level)
    app_logger.propagate = False
    _replace_handlers(app_logger, _make_handler())

    uvicorn_level = max(resolved_level, logging.INFO)
    logging.getLogger("uvicorn").setLevel(uvicorn_level)
    logging.getLogger("uvicorn.error").setLevel(uvicorn_level)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    for lib in [
        "asyncio",
        "httpx",
        "openai",
        "urllib3",
        "sentence_transformers",
        "transformers",
        "torch",
        "nemo",
        "pytorch_lightning",
    ]:
        logging.getLogger(lib).setLevel(logging.WARNING)

    return resolved_level


def uvicorn_log_level(level=None) -> str:
    return logging.getLevelName(resolve_log_level(level)).lower()
