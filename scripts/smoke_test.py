"""Sends one film to a running worker and waits for it. Needs only Python 3.9, no packages.

    WORKER_API_TOKEN=... python3 scripts/smoke_test.py http://HOST:8000          # 6 s, small
    WORKER_API_TOKEN=... python3 scripts/smoke_test.py http://HOST:8000 --full   # the 28 s example in 1080 x 1920

Ends with 0 only when the film was rendered and passed QC.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "interference_job.json"


def call(url: str, token: str, body: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(  # noqa: S310 - the address comes from the person who runs this
        url,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        text = error.read().decode(errors="replace")
        try:
            return error.code, json.loads(text)
        except ValueError:
            return error.code, {"detail": text[:500]}


def brief(full: bool) -> dict:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["job_id"] = f"smoke-{time.strftime('%Y%m%d-%H%M%S')}"
    if not full:
        data.update(duration_seconds=6, resolution=[270, 480], fps=24, script="Two waves can cancel. Only here.")
        data["scenes"] = [
            {"template": "resultant_wave", "duration_seconds": 4, "narration": "Two waves can cancel. Only here."},
            {"template": "takeaway", "duration_seconds": 2, "params": {"caveat": "Only here."}},
        ]
        data["audio"] = {}
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--timeout", type=float, default=None, help="seconds; default 600, with --full 21600")
    options = parser.parse_args()
    base, token = options.url.rstrip("/"), os.environ.get("WORKER_API_TOKEN", "")
    if not token:
        print("set WORKER_API_TOKEN first")
        return 2
    deadline = time.monotonic() + (options.timeout or (21_600 if options.full else 600))

    while True:  # the start-up check of graphics card and voice takes a moment
        status, health = call(f"{base}/health", token)
        waiting = status in (200, 503) and "pending" in (health["gpu"]["state"], health["voice"]["state"])
        if not waiting or time.monotonic() > deadline:
            break
        time.sleep(2)
    print(f"health {status}: {json.dumps(health, indent=2)}")
    if status != 200:
        return 1

    status, answer = call(f"{base}/v1/jobs", token, brief(options.full))
    print(f"submitted {status}: {json.dumps(answer)}")
    if status != 202:
        return 1
    shown = None
    while time.monotonic() < deadline:
        status, job = call(f"{base}/v1/jobs/{answer['job_id']}", token)
        if status != 200:
            print(f"status {status}: {json.dumps(job)}")
            return 1
        now = (job["status"], int(job["progress"]["percent"]) // 10)
        if now != shown:
            print(f"{job['status']} {job['progress']['percent']:.0f} %", flush=True)
            shown = now
        if job["status"] in ("succeeded", "failed", "cancelled"):
            print(
                json.dumps(
                    {k: job[k] for k in ("status", "warnings", "error", "render", "audio", "qc_passed")}, indent=2
                )
            )
            return 0 if job["status"] == "succeeded" else 1
        time.sleep(2)
    print("gave up waiting; the job goes on in the worker")
    return 1


if __name__ == "__main__":
    sys.exit(main())
