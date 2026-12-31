"""The private HTTP API. Every path needs the bearer token."""

from __future__ import annotations

import hmac
import json
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .config import Settings
from .models import JOB_ID_PATTERN, ArtifactManifest, Health, JobManifest, JobSubmission, ProductionBrief
from .store import CorruptJob, JobNotFound
from .worker import (
    BriefConflict,
    DiskFull,
    QueueFull,
    TextTooLong,
    UnspeakableText,
    UnsupportedCharacters,
    Worker,
)

JobIdPath = Annotated[str, Path(pattern=JOB_ID_PATTERN)]


class Guard:
    """Checks the token and the size of a request before any of it is parsed."""

    def __init__(self, app: Any, token: str, max_body_bytes: int) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode()
        self._limit = max_body_bytes

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # no websockets here
            return await send({"type": "websocket.close", "code": 1008})
        sent = [value for name, value in scope["headers"] if name == b"authorization"]
        if len(sent) != 1 or not hmac.compare_digest(sent[0], self._expected):
            response = _error(401, "unauthorized", "missing or wrong bearer token", {"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return None
            body += message.get("body", b"")
            if len(body) > self._limit:
                response = _error(413, "payload_too_large", f"a request may hold at most {self._limit} bytes")
                return await response(scope, receive, send)
            if not message.get("more_body"):
                break
        replayed = False

        async def replay() -> dict:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, send)


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": {"code": code, "message": message}}, status, headers)


def _refuse(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def create_app(settings: Settings, worker: Worker | None = None) -> FastAPI:
    worker = worker or Worker(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        worker.start()
        try:
            yield
        finally:
            worker.stop()

    # The interactive docs would load scripts from a CDN; the contract is in schemas/ instead.
    app = FastAPI(
        title="Blender render worker", version=__version__, lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url=None,
    )  # fmt: skip
    app.add_middleware(Guard, token=settings.api_token, max_body_bytes=settings.max_body_bytes)

    @app.exception_handler(RequestValidationError)
    def _invalid(_request: Any, error: RequestValidationError) -> JSONResponse:
        """Names the fields without repeating their content, which can be large or not even valid text."""
        found = [f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in error.errors()[:10]]
        return _error(422, "invalid_request", "; ".join(found).encode("ascii", "backslashreplace").decode()[:2000])

    @app.exception_handler(400)
    def _unreadable(_request: Any, _error_: Exception) -> JSONResponse:
        """FastAPI's own answer to a body that is not UTF-8 or is nested too deeply."""
        return _error(422, "invalid_request", "the body is not readable JSON in UTF-8")

    @app.exception_handler(JobNotFound)
    def _not_found(_request: Any, _error_: JobNotFound) -> JSONResponse:
        return _error(404, "job_not_found", "there is no job with this id")

    @app.exception_handler(CorruptJob)
    def _corrupt(_request: Any, error: CorruptJob) -> JSONResponse:
        return _error(500, "job_state_corrupt", str(error))

    @app.get("/health", response_model=Health)
    def health(response: Response) -> Health:
        report = _health(settings, worker)
        response.status_code = 503 if report.status == "error" else 200
        return report

    @app.post("/v1/jobs", response_model=JobSubmission, status_code=202)
    def submit(brief: ProductionBrief, response: Response) -> JobSubmission:
        if settings.require_approval and not brief.approved:
            raise _refuse(403, "not_approved", "approval.state must be 'approved' before a brief goes into production")
        try:
            manifest, duplicate = worker.submit(brief)
        except BriefConflict:
            raise _refuse(
                409, "job_id_taken", "this job_id belongs to a different brief; submit the changed brief under a new id"
            ) from None
        except UnsupportedCharacters as error:
            raise _refuse(422, "unsupported_characters", f"the font cannot show these characters: {error}") from None
        except TextTooLong as error:
            raise _refuse(422, "text_too_long", f"this point is too wide for one line, shorten it: {error}") from None
        except UnspeakableText as error:
            message = f"the voice does not know how to say this, write it in words: {error}"
            raise _refuse(422, "unspeakable_text", message) from None
        except QueueFull:
            raise _refuse(429, "queue_full", f"{settings.max_queued_jobs} jobs are already waiting") from None
        except DiskFull:
            raise _refuse(507, "disk_full", f"less than {settings.min_free_disk_gb:g} GB free") from None
        if duplicate:
            response.status_code = 200
        return JobSubmission(
            job_id=manifest.job_id,
            status=manifest.status,
            duplicate=duplicate,
            status_url=f"/v1/jobs/{manifest.job_id}",
        )

    @app.get("/v1/jobs/{job_id}", response_model=JobManifest)
    def status(job_id: JobIdPath) -> JobManifest:
        return worker.store.load(job_id)

    @app.get("/v1/jobs/{job_id}/artifacts", response_model=ArtifactManifest)
    def artifacts(job_id: JobIdPath) -> ArtifactManifest:
        manifest = worker.store.load(job_id)
        return ArtifactManifest(job_id=job_id, status=manifest.status, artifacts=manifest.artifacts)

    @app.post("/v1/jobs/{job_id}/cancel", response_model=JobManifest, status_code=202)
    def cancel(job_id: JobIdPath, response: Response) -> JobManifest:
        manifest = worker.cancel(job_id)
        if manifest.status.terminal:
            response.status_code = 200
        return manifest

    return app


def _health(settings: Settings, worker: Worker) -> Health:
    diagnostics = worker.diagnostics
    problems = list(diagnostics.problems)
    writable, free = True, None
    try:
        with tempfile.TemporaryFile(dir=settings.workspace_root) as probe:
            probe.write(b"ok")
        free = worker.free_disk_gb()
    except OSError as error:
        writable = False
        problems.append(f"the workspace is not writable: {error.strerror}")
    if free is not None and free < settings.min_free_disk_gb:
        problems.append(f"only {free:.1f} GB free, no job starts below {settings.min_free_disk_gb:g} GB")
    problems += [f"job {job_id}: {text}" for job_id, text in sorted(worker.job_problems.copy().items())]
    queued, active = worker.snapshot()
    return Health(
        status="error" if not (writable and diagnostics.can_render) else "degraded" if problems else "ok",
        problems=problems,
        worker_version=__version__,
        blender_version=diagnostics.blender_version,
        ffmpeg_version=diagnostics.ffmpeg_version,
        workspace_writable=writable,
        free_disk_gb=None if free is None else round(free, 1),
        gpu=diagnostics.gpu,
        voice=diagnostics.voice,
        queued_jobs=queued,
        active_jobs=active,
    )


def dump_error(error: Exception) -> str:
    return json.dumps({"level": "ERROR", "logger": "worker", "message": str(error)})
