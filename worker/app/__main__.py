"""`python -m app`: read the environment, then serve. One process only, it owns the render queue."""

from __future__ import annotations

import os
import resource
import sys

import uvicorn

from . import logs
from .config import ConfigError, Settings
from .main import create_app, dump_error


def main() -> int:
    try:
        settings = Settings.from_env()
    except ConfigError as error:
        print(dump_error(error), flush=True)
        return 2
    os.umask(0o022)  # other apps read the results under another user id
    _, most = resource.getrlimit(resource.RLIMIT_NOFILE)  # so that idle connections cannot use up all files
    resource.setrlimit(resource.RLIMIT_NOFILE, (most, most))
    logs.configure(settings.log_level)
    uvicorn.run(
        create_app(settings), host=settings.host, port=settings.port, log_config=None, server_header=False,
        timeout_graceful_shutdown=5, h11_max_incomplete_event_size=16_384,
    )  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
