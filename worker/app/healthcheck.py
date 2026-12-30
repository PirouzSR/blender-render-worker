"""Docker health check. Runs inside the container, where the token is known, so /health stays protected."""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request


def main() -> int:
    request = urllib.request.Request(
        f"http://127.0.0.1:{os.environ.get('PORT') or 8000}/health",
        headers={"Authorization": f"Bearer {os.environ.get('WORKER_API_TOKEN', '').strip()}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return 0 if response.status == 200 else 1
    except (urllib.error.URLError, OSError) as error:
        print(error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
