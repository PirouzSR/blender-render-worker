"""The HTTP contract, against a worker whose Blender is a stand-in. FFmpeg is not needed here."""

import json

import pytest
from conftest import AUTH, ROOT, wait_for
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.main import create_app
from app.models import JobStatus
from app.worker import Worker

JSON = AUTH | {"Content-Type": "application/json"}


def schema(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")))


@pytest.fixture
def client(settings, blender):
    blender.faults(slow=0.2)  # jobs stay in the renderer for the length of a test
    worker = Worker(settings)
    with TestClient(create_app(settings, worker)) as client:
        client.worker = worker
        yield client


@pytest.mark.parametrize(
    "header", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": AUTH["Authorization"][7:]}]
)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/health"),
        ("POST", "/v1/jobs"),
        ("GET", "/v1/jobs/abc"),
        ("POST", "/v1/jobs/abc/cancel"),
        ("GET", "/nope"),
    ],
)
def test_everything_needs_the_token(client, header, method, path):
    response = client.request(method, path, headers=header)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "unauthorized"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_interactive_docs(client, path):
    assert client.get(path, headers=AUTH).status_code == 404


def test_health(client):
    report = wait_for(lambda: (r := client.get("/health", headers=AUTH).json())["gpu"]["state"] != "pending" and r)
    assert report["workspace_writable"]
    assert report["blender_version"] == "Blender 0.0.0 fake"
    assert report["gpu"] == {"state": "available", "renderer": "fake gpu", "detail": None}
    schema("health").validate(report)


def test_submit_status_cancel(client, small):
    response = client.post("/v1/jobs", json=small, headers=AUTH)
    assert response.status_code == 202
    schema("job_submission").validate(response.json())
    assert response.json() == {
        "job_id": "small-001", "status": "queued", "duplicate": False, "status_url": "/v1/jobs/small-001",
    }  # fmt: skip
    status = wait_for(
        lambda: (r := client.get("/v1/jobs/small-001", headers=AUTH).json())["status"] == "rendering" and r
    )
    schema("job_status").validate(status)
    assert client.post("/v1/jobs/small-001/cancel", headers=AUTH).status_code == 202
    status = wait_for(
        lambda: (r := client.get("/v1/jobs/small-001", headers=AUTH).json())["status"] == "cancelled" and r
    )
    assert status["error"] is None
    again = client.post("/v1/jobs/small-001/cancel", headers=AUTH)
    assert (again.status_code, again.json()["status"]) == (200, "cancelled")
    artifacts = client.get("/v1/jobs/small-001/artifacts", headers=AUTH).json()
    schema("artifact_manifest").validate(artifacts)
    assert {a["kind"] for a in artifacts["artifacts"]} >= {"brief", "log"}
    assert all(a["path"].startswith("jobs/small-001/") for a in artifacts["artifacts"])


def test_same_brief_again_starts_nothing(client, small):
    first = client.post("/v1/jobs", json=small, headers=AUTH)
    second = client.post("/v1/jobs", content=json.dumps(small, indent=4), headers=JSON)
    assert (first.status_code, second.status_code) == (202, 200)
    assert second.json()["duplicate"]


def test_changed_brief_needs_a_new_id(client, small):
    client.post("/v1/jobs", json=small, headers=AUTH)
    response = client.post("/v1/jobs", json=small | {"topic": "Something else"}, headers=AUTH)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "job_id_taken"
    assert client.worker.store.brief("small-001").topic == small["topic"]


@pytest.mark.parametrize("approval", [None, {"state": "pending"}, {"state": "rejected"}])
def test_nothing_is_rendered_without_approval(client, small, approval):
    response = client.post("/v1/jobs", json=small | {"approval": approval}, headers=AUTH)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "not_approved"
    assert client.get("/v1/jobs/small-001", headers=AUTH).status_code == 404


def test_bad_requests(client, small):
    assert client.post("/v1/jobs", content="{", headers=JSON).status_code == 422
    for unreadable in ("[" * 100_000, json.dumps(small | {"topic": "Größe"}, ensure_ascii=False).encode("latin-1")):
        response = client.post("/v1/jobs", content=unreadable, headers=JSON)
        assert (response.status_code, response.json()["detail"]["code"]) == (422, "invalid_request")
    assert client.post("/v1/jobs", json=small | {"extra": 1}, headers=AUTH).status_code == 422
    assert client.get("/v1/jobs/unknown-job", headers=AUTH).status_code == 404
    assert client.get("/v1/jobs/..%2F..%2Fetc", headers=AUTH).status_code in (404, 422)
    assert client.get("/v1/jobs/x", headers=AUTH).status_code == 422


def test_health_says_whether_the_voice_works(client):
    report = wait_for(lambda: (r := client.get("/health", headers=AUTH).json())["voice"]["state"] != "pending" and r)
    assert report["voice"] == {"state": "available", "model": "fake voice", "detail": None}
    assert report["status"] == "ok"


def test_without_a_voice_the_worker_still_works(settings, voice):
    voice.faults(missing=True)
    worker = Worker(settings)
    with TestClient(create_app(settings, worker)) as client:
        report = wait_for(
            lambda: (r := client.get("/health", headers=AUTH).json())["voice"]["state"] != "pending" and r
        )
        assert (report["status"], report["voice"]["state"]) == ("degraded", "unavailable")
        assert "no model here" in report["voice"]["detail"]
        assert any("the voice does not work" in problem for problem in report["problems"])


def test_signs_that_the_voice_cannot_say_are_refused(client, spoken):
    spoken["scenes"][0]["narration"] = "Take x^2 at 10:30. That is all."
    response = client.post("/v1/jobs", json=spoken, headers=AUTH)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "unspeakable_text"
    assert "scene 1" in detail["message"]
    assert "^" in detail["message"]
    silent = spoken | {"audio": {"voice": "none"}}
    assert client.post("/v1/jobs", json=silent, headers=AUTH).status_code == 202  # nobody has to say it


def test_letters_the_font_does_not_have_are_refused(client, small):
    response = client.post("/v1/jobs", json=small | {"script": "Waves \U0001f30a cancel here."}, headers=AUTH)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "unsupported_characters"
    assert "U+1F30A" in response.json()["detail"]["message"]


@pytest.mark.parametrize("text", ["Only h\\u0000ere, not there.", "half a wave \\ud83c and more"])
@pytest.mark.parametrize("field", ["script", "topic"])
def test_broken_text_is_the_fault_of_the_brief(client, small, field, text):
    body = json.dumps(small | {field: "MARK"}).replace("MARK", text)
    response = client.post("/v1/jobs", content=body, headers=JSON)
    if field == "topic" and "u0000" in text:
        assert response.status_code == 202  # never shown, and stored as JSON
        return
    assert response.status_code == 422
    assert response.json()["detail"]["code"] in ("invalid_request", "unsupported_characters")


def test_refusal_names_the_fields_and_stays_short(client, small):
    response = client.post("/v1/jobs", json=small | {"fps": 29, "audience": "x" * 100_000}, headers=AUTH)
    detail = response.json()["detail"]
    assert (response.status_code, detail["code"]) == (422, "invalid_request")
    assert "fps" in detail["message"]
    assert "audience" in detail["message"]
    assert len(response.content) < 3000
    body = json.dumps(small).replace('"fps": 24', '"fps": NaN')
    assert client.post("/v1/jobs", content=body, headers=JSON).status_code == 422


def test_point_that_cannot_fit_is_refused_at_once(client, small):
    small["scenes"][1]["params"] = {"points": ["Same frequency", "SAME WAVELENGTH FOR BOTH"]}
    response = client.post("/v1/jobs", json=small, headers=AUTH)
    assert (response.status_code, response.json()["detail"]["code"]) == (422, "text_too_long")


def test_narrow_spaces_take_no_more_room_than_normal_ones(client, small):
    small["scenes"][1]["params"] = {"points": ["1\u202f000\u202f000\u202f000 waves here"]}
    assert client.post("/v1/jobs", json=small, headers=AUTH).status_code == 202


def test_health_reports_a_workspace_that_is_gone(client, settings):
    moved = settings.workspace_root.rename(settings.workspace_root.with_name("moved"))
    try:
        response = client.get("/health", headers=AUTH)
    finally:
        moved.rename(settings.workspace_root)
    assert (response.status_code, response.json()["status"]) == (503, "error")
    assert not response.json()["workspace_writable"]


def test_health_fails_when_nothing_can_render(client):
    wait_for(lambda: client.worker.diagnostics.gpu.state != "pending")
    client.worker.diagnostics.can_render = False
    assert client.get("/health", headers=AUTH).status_code == 503


def test_large_bodies_are_refused(client, settings):
    big = "x" * (settings.max_body_bytes + 1)
    assert client.post("/v1/jobs", content=big, headers=AUTH).status_code == 413
    chunks = (b"x" * 65_536 for _ in range(10))  # no content-length
    assert client.post("/v1/jobs", content=chunks, headers=AUTH).status_code == 413


def test_queue_has_an_end(settings, blender, small):
    from dataclasses import replace

    blender.faults(slow=0.5)
    settings = replace(settings, max_queued_jobs=1)
    with TestClient(create_app(settings)) as client:
        codes = [
            client.post("/v1/jobs", json=small | {"job_id": f"job-{i}"}, headers=AUTH).status_code for i in range(4)
        ]
        # A known job is answered even while the queue is full.
        assert client.post("/v1/jobs", json=small | {"job_id": "job-0"}, headers=AUTH).status_code == 200
    assert codes[0] == 202
    assert 429 in codes


def test_full_disk_is_refused(settings, small):
    from dataclasses import replace

    with TestClient(create_app(replace(settings, min_free_disk_gb=10**6))) as client:
        response = client.post("/v1/jobs", json=small, headers=AUTH)
        assert response.status_code == 507
        assert client.get("/health", headers=AUTH).json()["status"] == "degraded"


def test_second_worker_on_the_same_workspace_does_not_start(client, settings):
    with pytest.raises(RuntimeError, match="another worker"):
        Worker(settings).start()


def test_cancel_in_the_queue(client, small):
    client.post("/v1/jobs", json=small, headers=AUTH)
    client.post("/v1/jobs", json=small | {"job_id": "waiting-1"}, headers=AUTH)
    response = client.post("/v1/jobs/waiting-1/cancel", headers=AUTH)
    assert (response.status_code, response.json()["status"]) == (200, "cancelled")
    assert client.worker.store.load("waiting-1").status is JobStatus.CANCELLED
