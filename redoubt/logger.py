# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
Logging module for Redoubt

Typical usage:
    from . import logger as logger_mod
    logger = logger_mod.get_logger(__name__)
    ...
    try:
        ...
    except Exception:
        logger.exception("Error...")
"""

import logging
import os

## Define log dir and file

LOG_DIR = os.path.join(os.path.expanduser("~"), ".redoubt")
LOG_FILE = os.path.join(LOG_DIR, "redoubt.log")

_configured = False


## Configure logger and define calling method


def _configure_root():
    """Configure logger file, format and calling scheme"""
    global _configured
    if _configured:
        return

    os.makedirs(LOG_DIR, mode=0o700, exist_ok=True)
    try:  # logs and identity.enc/redoubt.db live here: no other local user has any business in it
        os.chmod(LOG_DIR, 0o700)
    except OSError:
        pass  # best-effort on Windows, where chmod has limited effect

    # create the log 0o600 BEFORE logging opens it (default umask would make it world-readable);
    # also tightens an old one
    try:
        os.close(os.open(LOG_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600))
        os.chmod(LOG_FILE, 0o600)
    except OSError:
        pass

    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )

    root = logging.getLogger("redoubt")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    root.propagate = False  # Don't propagate to python logger

    _configured = True


def get_logger(name: str) -> logging.Logger:
    """To call as get_logger(__name__) in every module that needs logging"""
    _configure_root()
    return logging.getLogger(f"redoubt.{name}")
