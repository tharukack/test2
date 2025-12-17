import logging
import colorlog

def setup_logging(level=logging.DEBUG):
    # 1. Create a separate logger for your application
    bugsy_logger = logging.getLogger("app")
    bugsy_logger.setLevel(level)

    # 2. Remove inherited handlers so it doesn't propagate to root
    bugsy_logger.propagate = False

    # 3. Remove existing handlers to avoid duplicates
    while bugsy_logger.handlers:
        bugsy_logger.handlers.pop()

    # 4. Create colored console handler ONLY for your app
    console_handler = colorlog.StreamHandler()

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
        }
    )

    console_handler.setFormatter(formatter)
    bugsy_logger.addHandler(console_handler)

    # 5. Keep uvicorn's logging unchanged
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    # 6. If you want: silence other noisy libs
    noisy_libs = ["httpx", "asyncio", "openai", "urllib3"]
    for lib in noisy_libs:
        logging.getLogger(lib).setLevel(logging.WARNING)