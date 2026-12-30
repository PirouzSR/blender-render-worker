import json
import os
from pathlib import Path

import pytest

from app.models import JobStatus, ProductionBrief
from app.store import CorruptJob, JobNotFound, JobStore, WorkspaceLock, write_atomic


@pytest.fixture
def store(tmp_path):
    store = JobStore(tmp_path)
    store.prepare()
    return store


def set_status(store, job_id, *states):
    for state in states:
        store.update(job_id, lambda m, s=state: setattr(m, "status", s))


def test_create_writes_a_complete_job(store, brief):
    store.create(brief)
    folder = store.jobs_dir / brief.job_id
    assert sorted(p.name for p in folder.iterdir()) == ["exports", "input.json", "manifest.json", "renders"]
    assert store.brief(brief.job_id) == brief
    assert store.load(brief.job_id).status is JobStatus.QUEUED
    assert (folder / "manifest.json").stat().st_mode & 0o777 == 0o644


def test_create_never_touches_an_existing_job(store, brief):
    store.create(brief)
    before = (store.jobs_dir / brief.job_id / "input.json").read_bytes()
    assert store.create(brief.model_copy(update={"topic": "Other"})) is None
    assert (store.jobs_dir / brief.job_id / "input.json").read_bytes() == before


@pytest.mark.parametrize("job_id", ["../x", "a/../../b", "/etc", "", ".", "x\n"])
def test_paths_come_only_from_valid_ids(store, job_id):
    with pytest.raises(JobNotFound):
        store.load(job_id)


def test_symlinked_job_folder_is_refused(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (store.jobs_dir / "linked-job").symlink_to(outside)
    with pytest.raises(CorruptJob):
        store.load("linked-job")


def test_illegal_transitions(store, brief):
    store.create(brief)
    with pytest.raises(RuntimeError):
        set_status(store, brief.job_id, JobStatus.SUCCEEDED)
    set_status(store, brief.job_id, JobStatus.VALIDATING, JobStatus.CANCELLED)
    with pytest.raises(RuntimeError):
        set_status(store, brief.job_id, JobStatus.QUEUED)
    assert store.load(brief.job_id).finished_at


def test_damaged_manifest_is_reported_not_guessed(store, brief):
    store.create(brief)
    (store.jobs_dir / brief.job_id / "manifest.json").write_text('{"job_id": "smal')
    with pytest.raises(CorruptJob):
        store.load(brief.job_id)
    problems = {}
    assert list(store.unfinished(problems)) == []
    assert "manifest.json" in problems[brief.job_id]


def test_unfinished_is_oldest_first(store, small):
    for name in ("job-c", "job-a", "job-b"):
        store.create(ProductionBrief.model_validate(small | {"job_id": name}))
    set_status(store, "job-a", JobStatus.CANCELLED)
    assert [m.job_id for m in store.unfinished({})] == ["job-c", "job-b"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root may read everything")
def test_a_private_folder_does_not_hide_the_other_jobs(store, brief):
    store.create(brief)
    private = store.jobs_dir / "archive"
    private.mkdir(mode=0)
    try:
        problems = {}
        assert [m.job_id for m in store.unfinished(problems)] == [brief.job_id]
        assert list(problems) == ["archive"]
    finally:
        private.chmod(0o700)


def test_a_file_that_may_not_be_read_does_not_hide_the_other_jobs(store, small, monkeypatch):
    """The same for root, as which CI runs."""
    for name in ("job-1", "private"):
        store.create(ProductionBrief.model_validate(small | {"job_id": name}))
    real = Path.read_bytes

    def guarded(path):
        if path.parent.name == "private":
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", guarded)
    problems = {}
    assert [m.job_id for m in store.unfinished(problems)] == ["job-1"]
    assert list(problems) == ["private"]


def test_works_where_modes_cannot_be_changed(store, brief, monkeypatch):
    """Datasets with the SMB preset of TrueNAS refuse every chmod."""

    def refuse(*_args, **_kwargs):
        raise PermissionError(1, "Operation not permitted")

    for name in ("chmod", "fchmod", "lchmod"):
        monkeypatch.setattr(os, name, refuse, raising=False)
    store.create(brief)
    assert (store.jobs_dir / brief.job_id).stat().st_mode & 0o777 == 0o755


def test_atomic_write_leaves_no_litter(tmp_path):
    target = tmp_path / "file.json"
    write_atomic(target, json.dumps({"a": 1}))
    with pytest.raises(UnicodeEncodeError):
        write_atomic(target, "\ud800")
    assert target.read_text() == '{"a": 1}'
    assert [p.name for p in tmp_path.iterdir()] == ["file.json"]


def test_only_one_worker_per_workspace(tmp_path):
    first, second = WorkspaceLock(tmp_path), WorkspaceLock(tmp_path)
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
