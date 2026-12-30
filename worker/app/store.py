"""Job folders on disk. The manifest is the only truth about a job, so a restart forgets nothing."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from pydantic import ValidationError

from . import __version__
from .models import JOB_ID_PATTERN, JobManifest, JobStatus, ProductionBrief, Progress

logger = logging.getLogger("store")

_JOB_ID = re.compile(JOB_ID_PATTERN)
_STAGING_PREFIX = ".new-"

_ALLOWED: dict[JobStatus, set[JobStatus]] = {
    JobStatus.QUEUED: {JobStatus.VALIDATING},
    JobStatus.VALIDATING: {JobStatus.RENDERING},
    JobStatus.RENDERING: {JobStatus.ENCODING},
    JobStatus.ENCODING: {JobStatus.QC},
    JobStatus.QC: {JobStatus.SUCCEEDED},
}


class JobNotFound(LookupError):
    pass


class CorruptJob(RuntimeError):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


def write_atomic(path: Path, text: str) -> None:
    """Readers see the old file or the new one, never half of one, even after a power cut."""
    # No tempfile: it makes private files, and datasets with some ACL settings refuse the chmod that would
    # open them for other apps. No path has two writers at a time.
    temporary = path.with_name(f".{path.name}.new")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


class JobStore:
    def __init__(self, workspace_root: Path) -> None:
        self.root = workspace_root.resolve()
        self.jobs_dir = self.root / "jobs"
        self._lock = threading.RLock()

    def prepare(self) -> None:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        for leftover in self.jobs_dir.glob(f"{_STAGING_PREFIX}*"):
            shutil.rmtree(leftover, ignore_errors=True)

    def job_dir(self, job_id: str) -> Path:
        """The only place where a job id becomes a path."""
        if not _JOB_ID.fullmatch(job_id):
            raise JobNotFound(job_id)
        path = self.jobs_dir / job_id
        if path.is_symlink():
            raise CorruptJob(f"{job_id}: the job folder is a symbolic link")
        return path

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def create(self, brief: ProductionBrief) -> JobManifest | None:
        """Make the job folder, complete or not at all. None means the id is taken."""
        now = utcnow()
        manifest = JobManifest(
            job_id=brief.job_id,
            status=JobStatus.QUEUED,
            brief_sha256=brief.fingerprint(),
            worker_version=__version__,
            created_at=now,
            updated_at=now,
            progress=Progress(frames_total=brief.total_frames),
        )
        target = self.job_dir(brief.job_id)
        with self._lock:
            if target.exists():
                return None
            staging = self.jobs_dir / f"{_STAGING_PREFIX}{brief.job_id}"
            shutil.rmtree(staging, ignore_errors=True)
            try:
                for name in ("renders", "exports"):
                    (staging / name).mkdir(parents=True)
                write_atomic(staging / "input.json", brief.model_dump_json(indent=2) + "\n")
                write_atomic(staging / "manifest.json", manifest.model_dump_json(indent=2) + "\n")
                staging.rename(target)
            except BaseException:
                shutil.rmtree(staging, ignore_errors=True)
                raise
        return manifest

    def load(self, job_id: str) -> JobManifest:
        path = self.job_dir(job_id) / "manifest.json"
        try:
            manifest = JobManifest.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            raise JobNotFound(job_id) from None
        except PermissionError:
            raise CorruptJob(f"{job_id}: the worker may not read manifest.json") from None
        except ValidationError as error:
            raise CorruptJob(f"{job_id}: manifest.json is not readable ({error.error_count()} problems)") from error
        if manifest.job_id != job_id:  # case-insensitive datasets: "Demo" would open the folder of "demo"
            raise JobNotFound(job_id)
        return manifest

    def brief(self, job_id: str) -> ProductionBrief:
        path = self.job_dir(job_id) / "input.json"
        try:
            return ProductionBrief.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            raise CorruptJob(f"{job_id}: input.json is missing") from None
        except ValidationError as error:
            raise CorruptJob(f"{job_id}: input.json no longer fits the contract: {error}") from error

    def update(self, job_id: str, change: Callable[[JobManifest], None]) -> JobManifest:
        """Read, change and write one manifest as a single step."""
        with self._lock:
            manifest = self.load(job_id)
            before = manifest.status
            change(manifest)
            if manifest.status is not before:
                _check_transition(before, manifest.status)
                if manifest.status.terminal:
                    manifest.finished_at = utcnow()
            manifest.updated_at = utcnow()
            write_atomic(self.job_dir(job_id) / "manifest.json", manifest.model_dump_json(indent=2) + "\n")
            return manifest

    def unfinished(self, unreadable: dict[str, str]) -> Iterator[JobManifest]:
        """Jobs to pick up after a start, oldest first. Unreadable ones are left alone and reported."""
        found = []
        for entry in self.jobs_dir.iterdir():
            if not _JOB_ID.fullmatch(entry.name) or not entry.is_dir():
                continue
            try:
                manifest = self.load(entry.name)
            except JobNotFound:
                continue
            except (CorruptJob, OSError) as error:
                logger.warning("job folder skipped", extra={"job_id": entry.name, "error": str(error)})
                unreadable[entry.name] = str(error)
                continue
            if not manifest.status.terminal:
                found.append(manifest)
        yield from sorted(found, key=lambda m: (m.created_at, m.job_id))


def _check_transition(before: JobStatus, after: JobStatus) -> None:
    if before.terminal:
        raise RuntimeError(f"a job that is {before} cannot become {after}")
    # Every running state may end early, or return to the queue when the worker stops.
    if after in (JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.QUEUED):
        return
    if after not in _ALLOWED[before]:
        raise RuntimeError(f"illegal job transition {before} -> {after}")


class WorkspaceLock:
    """Two workers on one workspace would render the same job twice."""

    def __init__(self, root: Path) -> None:
        self._path = root / ".worker.lock"
        self._handle: IO[str] | None = None

    def acquire(self) -> bool:
        handle = self._path.open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            self._handle.close()
            self._handle = None


def sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
