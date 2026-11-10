"""Logging setup.

On a BusyBox image there is normally a syslogd listening on /dev/log, so the
service logs there (and therefore into ``logread``) like every other system
service.  If /dev/log is missing we fall back to a plain file, and if that
is not writable either we keep logging to stderr.  A failed log path must
never stop the service from running - that is itself an availability bug.
"""

import logging
import logging.handlers
import os

LOGGER_NAME = "plugnode"
SYSLOG_SOCKET = "/dev/log"

LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "warn": logging.WARNING,
    "error": logging.ERROR,
}


def _level(level):
    if isinstance(level, int):
        return level
    try:
        return LEVELS[str(level).lower()]
    except KeyError:
        return logging.INFO


def setup_logging(level="info", log_file=None, console=False, tag="sensord"):
    """Configure the ``plugnode`` logger and return it."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(_level(level))
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:                        # pragma: no cover
            pass
    logger.propagate = False

    formatter_syslog = logging.Formatter("%(name)s: %(message)s")
    formatter_full = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    if os.path.exists(SYSLOG_SOCKET):
        try:
            handler = logging.handlers.SysLogHandler(address=SYSLOG_SOCKET)
            handler.setFormatter(formatter_syslog)
            logger.addHandler(handler)
        except (OSError, ValueError):
            pass

    if log_file:
        try:
            directory = os.path.dirname(log_file)
            if directory:
                os.makedirs(directory, exist_ok=True)
            handler = logging.handlers.RotatingFileHandler(
                log_file, maxBytes=512 * 1024, backupCount=2)
            handler.setFormatter(formatter_full)
            logger.addHandler(handler)
        except OSError:
            pass

    if console or not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(formatter_full)
        logger.addHandler(handler)

    logger.debug("%s logging initialised (level=%s, file=%s)",
                 tag, level, log_file)
    return logger
