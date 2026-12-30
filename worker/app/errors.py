"""Failures with a stable code, so a client can branch on `error.code` instead of parsing prose."""

from __future__ import annotations


class JobError(Exception):
    """A job cannot continue. `code` ends up in the manifest and in the API response."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class JobCancelled(Exception):
    """Somebody asked for this job to stop."""


class WorkerStopping(Exception):
    """The container is shutting down; the job goes back to the queue."""
