"""Whole jobs through queue, stand-in Blender, real FFmpeg and QC, with planted faults."""

import errno
import json
import os
import subprocess
import threading
import time
from dataclasses import replace

import pytest
from conftest import TOKEN, needs_ffmpeg, wait_for, wait_until_done

from app import __version__, store
from app.models import JobStatus, ProductionBrief
from app.procs import JobLog, Stop, StopSignal
from app.qc import inspect
from app.worker import Worker

pytestmark = needs_ffmpeg


@pytest.fixture
def run(settings, brief):
    """Run one job to its end and return (manifest, folder)."""
    workers = []

    def start(**changes):
        worker = Worker(replace(settings, **changes))
        workers.append(worker)
        worker.start()
        worker.submit(brief)
        return wait_until_done(worker, brief.job_id), worker.store.job_dir(brief.job_id)

    yield start
    for worker in workers:
        worker.stop()


def failed_checks(folder):
    return {c["name"] for c in json.loads((folder / "qc.json").read_text())["checks"] if not c["passed"]}


def test_good_job(run, blender):
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert manifest.qc_passed
    assert manifest.progress.percent == 100
    assert (manifest.render.device, manifest.warnings) == ("gpu", [])
    assert {a.kind for a in manifest.artifacts} == {
        "video", "thumbnail", "captions", "qc_report", "layout_report", "blend", "brief", "log",
    }  # fmt: skip
    assert not list((folder / "exports").glob("partial*"))
    assert len(blender.calls) == 1
    # The stand-in draws nothing where the captions are, so whatever is dark there is a caption.
    argv = ["ffmpeg", "-v", "error", "-ss", "1", "-i", str(folder / "exports/final.mp4"), "-frames:v", "1"]
    argv += ["-vf", "crop=iw:ih*0.09:0:ih*0.57,format=gray", "-f", "rawvideo", "-"]
    assert min(subprocess.run(argv, capture_output=True, check=True).stdout) < 60


def test_secrets_stay_out_of_tools_and_logs(run, blender, monkeypatch):
    monkeypatch.setenv("WORKER_API_TOKEN", TOKEN)
    _, folder = run()
    assert "WORKER_API_TOKEN" not in blender.calls[0]["env"]
    assert not [p for p in folder.rglob("*") if p.is_file() and TOKEN.encode() in p.read_bytes()]


def test_crash_is_retried_and_finished_frames_are_kept(run, blender):
    blender.faults(gpu=["crash"])
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED
    assert [c["device"] for c in blender.calls] == ["gpu", "gpu"]
    assert '"rendered": 81' in (folder / "worker.log").read_text()  # 120 frames less the 39 before the crash


def test_falls_back_to_cpu_with_a_warning(run, blender):
    blender.faults(gpu=["crash", "crash"])
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED
    assert manifest.render.device == "cpu"
    assert "SIGSEGV" in manifest.warnings[0]
    assert len(list((folder / "renders").iterdir())) == 2  # pictures of two engines are never mixed


def test_faults_at_different_frames_do_not_cost_the_gpu(run, blender):
    blender.faults(gpu=[30, 90, 110])
    manifest, _ = run()
    assert (manifest.status, manifest.render.device, manifest.warnings) == (JobStatus.SUCCEEDED, "gpu", [])
    assert [c["device"] for c in blender.calls] == ["gpu"] * 4


def test_card_that_hangs_again_and_again_gives_way_to_the_cpu(run, blender):
    blender.faults(gpu=["hang30", "hang60", "hang90"])
    manifest, _ = run(stall_timeout_s=1)
    assert (manifest.status, manifest.render.device) == (JobStatus.SUCCEEDED, "cpu")
    assert [c["device"] for c in blender.calls] == ["gpu", "gpu", "cpu"]


def test_warns_about_a_caveat_nobody_can_read(settings, small):
    small["scenes"][1]["params"] = {"points": ["One", "Two", "Three", "Four"], "caveat": "And only near one spot. " * 3}
    worker = Worker(settings)
    worker.start()
    try:
        worker.submit(ProductionBrief.model_validate(small))
        manifest = wait_until_done(worker, "small-001")
        assert manifest.status is JobStatus.SUCCEEDED
        assert [w for w in manifest.warnings if "caveat is on screen for only 1.0 s" in w]
    finally:
        worker.stop()


def test_job_that_uses_the_gpu_corrects_the_start_up_check(settings, blender, brief):
    blender.faults(no_gpu=True)
    worker = Worker(replace(settings, render_device="gpu"))
    worker.start()
    try:
        wait_for(lambda: worker.diagnostics.gpu.state == "unavailable")
        assert not worker.diagnostics.can_render
        blender.faults()
        worker.submit(brief)
        assert wait_until_done(worker, brief.job_id).status is JobStatus.SUCCEEDED
        assert (worker.diagnostics.gpu.state, worker.diagnostics.problems) == ("available", [])
        assert worker.diagnostics.can_render
    finally:
        worker.stop()


def test_missing_gpu_goes_straight_to_the_cpu(run, blender):
    blender.faults(no_gpu=True)
    manifest, _ = run()
    assert (manifest.status, manifest.render.device) == (JobStatus.SUCCEEDED, "cpu")
    assert [c["device"] for c in blender.calls] == ["gpu", "cpu"]


def test_gpu_only_does_not_fall_back(run, blender):
    blender.faults(no_gpu=True)
    manifest, _ = run(render_device="gpu")
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "render_failed")


def test_unsuitable_brief_fails_at_once(run, blender):
    blender.faults(gpu=["layout"])
    manifest, _ = run()
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "text_too_long")
    assert len(blender.calls) == 1


def test_hanging_blender_is_killed_with_its_children(run, blender):
    blender.faults(cpu=["hang", "hang"])
    manifest, _ = run(render_device="cpu", stall_timeout_s=1)
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "render_failed")
    assert "stalled" in manifest.error.message
    child = int((blender.folder / "child.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


def test_total_time_limit(run, blender):
    blender.faults(slow=0.2)
    manifest, _ = run(render_timeout_s=2)
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "render_timeout")


def test_qc_rejects_empty_pictures(run, blender):
    blender.faults(gpu=["blank"])
    manifest, folder = run()
    assert (manifest.status, manifest.error.code, manifest.qc_passed) == (JobStatus.FAILED, "qc_failed", False)
    assert failed_checks(folder) >= {"no_blank_stretch", "first_and_last_picture"}
    assert "video" in {a.kind for a in manifest.artifacts}  # kept for a look at what went wrong


def test_qc_finds_a_single_lost_frame(run, blender):
    blender.faults(gpu=["lost"])
    manifest, folder = run()
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "qc_failed")
    assert failed_checks(folder) == {"lost_frames"}


def test_qc_rejects_a_frozen_film(run, blender):
    blender.faults(gpu=["frozen"])
    manifest, folder = run()
    assert (manifest.status, failed_checks(folder)) == (JobStatus.FAILED, {"not_frozen"})


@pytest.mark.parametrize(
    ("change", "check"),
    [
        ({}, None),
        ({"size": "480x270"}, "dimensions"),
        ({"fps": 25}, "frame_rate"),
        ({"seconds": 4}, "video_seconds"),
        ({"codec": "mpeg4"}, "video_codec"),
        ({"rate": 44100}, "audio_rate"),
        ({"audio": False}, "streams"),
    ],
)
def test_qc_rejects_the_wrong_kind_of_file(settings, brief, tmp_path, change, check):
    film = {"size": "270x480", "fps": 24, "seconds": 5, "codec": "libx264", "rate": 48000, "audio": True} | change
    video = tmp_path / "film.mp4"
    argv = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={film['size']}:rate={film['fps']}"]
    argv += ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={film['rate']}", "-map", "0:v"]
    argv += ["-map", "1:a", "-c:a", "aac"] if film["audio"] else []
    argv += ["-vf", "format=yuv420p,setsar=1", "-t", str(film["seconds"]), "-c:v", film["codec"], str(video)]
    subprocess.run(argv, check=True)
    report = inspect(settings, brief, video, tmp_path, JobLog(tmp_path / "log"), StopSignal())
    failed = {c.name for c in report.checks if not c.passed}
    if check:
        assert check in failed
    else:  # only what this plain test film lacks on purpose
        assert failed <= {"colour_tags", "index_at_start", "edit_lists"}


def test_cancel_in_the_last_moment_of_qc_counts(settings, brief, monkeypatch):
    worker = Worker(settings)

    def cancel_during_qc(*args):
        report = inspect(*args)
        assert not worker.cancel(brief.job_id).status.terminal
        return report

    monkeypatch.setattr("app.worker.inspect", cancel_during_qc)
    worker.start()
    try:
        worker.submit(brief)
        assert wait_until_done(worker, brief.job_id).status is JobStatus.CANCELLED
    finally:
        worker.stop()


@pytest.fixture
def full(monkeypatch):
    """While this is set, nothing can be written."""
    full = threading.Event()
    real_write, real_log = store.write_atomic, JobLog.write

    def guarded(real):
        def write(*args):
            if full.is_set():
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(*args)

        return write

    monkeypatch.setattr(store, "write_atomic", guarded(real_write))
    monkeypatch.setattr("app.worker.write_atomic", guarded(real_write))
    monkeypatch.setattr(JobLog, "write", guarded(real_log))
    monkeypatch.setattr("app.worker._RETRY_S", 0.2)
    return full


def test_full_disk_loses_no_job(settings, blender, small, full):
    blender.faults(slow=0.02)
    worker = Worker(settings)
    worker.start()
    try:
        for name in ("job-1", "job-2"):
            worker.submit(ProductionBrief.model_validate(small | {"job_id": name}))
        wait_for(lambda: worker.store.load("job-1").progress.frames_done > 5)
        full.set()
        wait_for(lambda: set(worker.job_problems) == {"job-1", "job-2"})
        assert "No space left" in worker.job_problems["job-1"]
        full.clear()
        wait_for(lambda: worker.snapshot()[1] and not worker.job_problems)  # not only once the film is finished
        for name in ("job-1", "job-2"):
            assert wait_until_done(worker, name).status is JobStatus.SUCCEEDED
        assert worker.job_problems == {}
    finally:
        worker.stop()


@pytest.mark.parametrize(("times", "status", "code"), [(1, "succeeded", None), (9, "failed", "interrupted_too_often")])
def test_disk_that_was_full_for_a_moment(run, monkeypatch, times, status, code):
    """The state can be written again at once, so the job must not be marked as failed."""
    left, real = [times], store.write_atomic

    def write(path, content):
        if path.name == "qc.json" and left[0]:
            left[0] -= 1
            raise OSError(errno.ENOSPC, "No space left on device")
        real(path, content)

    monkeypatch.setattr("app.worker.write_atomic", write)
    monkeypatch.setattr("app.worker._RETRY_S", 0.1)
    manifest, _ = run()
    assert (manifest.status, manifest.error and manifest.error.code) == (status, code)
    assert manifest.interruptions == min(times, 4)


def test_jobs_wait_until_there_is_enough_space(settings, blender, small):
    worker = Worker(replace(settings, min_free_disk_gb=5))
    worker.store.prepare()
    for name in ("job-1", "job-2"):
        worker.store.create(ProductionBrief.model_validate(small | {"job_id": name}))
    worker.free_disk_gb = lambda: 4  # some space is not enough
    worker.start()
    try:
        wait_for(lambda: worker.diagnostics.blender_version)
        time.sleep(0.3)
        assert worker.snapshot() == (2, [])
        with worker._changed:
            worker.free_disk_gb = lambda: 6
            worker._changed.notify_all()
        for name in ("job-1", "job-2"):
            assert wait_until_done(worker, name).status is JobStatus.SUCCEEDED
    finally:
        worker.stop()


def test_cancel_holds_although_the_disk_is_full(settings, blender, brief, full):
    blender.faults(slow=0.02)
    worker = Worker(settings)
    worker.start()
    try:
        worker.submit(brief)
        wait_for(lambda: worker.store.load(brief.job_id).progress.frames_done > 5)
        worker._active[brief.job_id].set(Stop.CANCELLED)  # as cancel() does, but certainly before the disk is full
        full.set()
        wait_for(lambda: worker.job_problems)
        full.clear()
        assert wait_until_done(worker, brief.job_id).status is JobStatus.CANCELLED
    finally:
        worker.stop()


def test_cancelling_a_job_that_waits_for_space_clears_its_problem(settings, blender, brief, full, monkeypatch):
    monkeypatch.setattr("app.worker._RETRY_S", 60)
    blender.faults(slow=0.02)
    worker = Worker(settings)
    worker.start()
    try:
        worker.submit(brief)
        wait_for(lambda: worker.store.load(brief.job_id).progress.frames_done > 5)
        full.set()
        wait_for(lambda: worker.job_problems)
        full.clear()
        assert worker.cancel(brief.job_id).status is JobStatus.CANCELLED
        assert (worker.job_problems, worker.snapshot()) == ({}, (0, []))
    finally:
        worker.stop()


def test_stops_and_starts_at_once_on_a_full_disk(settings, blender, brief, full, monkeypatch):
    monkeypatch.setattr("app.worker._RETRY_S", 60)
    blender.faults(slow=0.02)
    worker = Worker(settings)
    worker.start()
    worker.submit(brief)
    wait_for(lambda: worker.store.load(brief.job_id).progress.frames_done > 5)
    begin = time.monotonic()
    full.set()
    worker.stop()
    assert time.monotonic() - begin < 5
    assert not any(thread.is_alive() for thread in worker._threads)

    again = Worker(settings)
    again.start()  # the state still says 'rendering' and cannot be changed now
    try:
        assert again.snapshot() != (0, [])
        full.clear()
        with again._changed:
            again._changed.notify_all()
        assert wait_until_done(again, brief.job_id).status is JobStatus.SUCCEEDED
    finally:
        again.stop()


def test_broken_ffmpeg(run, tmp_path):
    broken = tmp_path / "ffmpeg"
    broken.write_text("#!/bin/sh\necho 'no space left' >&2\nexit 1\n")
    broken.chmod(0o755)
    manifest, _ = run(ffmpeg_bin=str(broken))
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "encode_failed")
    assert "no space left" in manifest.error.message


def test_next_job_runs_after_a_failed_one(settings, blender, small):
    blender.faults(gpu=["layout"])
    worker = Worker(settings)
    worker.start()
    try:
        for name in ("first-job", "second-job"):
            worker.submit(ProductionBrief.model_validate(small | {"job_id": name}))
        assert wait_until_done(worker, "first-job").status is JobStatus.FAILED
        assert wait_until_done(worker, "second-job").status is JobStatus.SUCCEEDED
    finally:
        worker.stop()


def test_clean_shutdown_continues_after_the_next_start(settings, blender, brief):
    blender.faults(slow=0.05)
    first = Worker(settings)
    first.start()
    first.submit(brief)
    wait_for(lambda: first.store.load(brief.job_id).progress.frames_done > 5)
    first.stop()
    manifest = first.store.load(brief.job_id)
    assert (manifest.status, manifest.interruptions) == (JobStatus.QUEUED, 0)
    blender.faults()
    second = Worker(settings)
    second.start()
    try:
        assert wait_until_done(second, brief.job_id).status is JobStatus.SUCCEEDED
        rendered = [
            json.loads(line.split("MW_DONE ")[1])["rendered"]
            for line in (second.store.job_dir(brief.job_id) / "worker.log").read_text().splitlines()
            if "MW_DONE" in line
        ]
        assert rendered[-1] < 120
    finally:
        second.stop()


@pytest.mark.parametrize(("earlier", "status"), [(0, JobStatus.SUCCEEDED), (3, JobStatus.FAILED)])
def test_killed_worker_resumes_but_not_forever(settings, brief, earlier, status):
    worker = Worker(settings)
    worker.store.prepare()
    worker.store.create(brief)

    def as_if_killed(manifest):
        manifest.status = JobStatus.VALIDATING
        manifest.interruptions = earlier
        manifest.worker_version = "0.0.1"

    worker.store.update(brief.job_id, as_if_killed)
    worker.start()
    try:
        manifest = wait_until_done(worker, brief.job_id)
        assert (manifest.status, manifest.interruptions) == (status, earlier + 1)
        if status is JobStatus.FAILED:
            assert manifest.error.code == "interrupted_too_often"
        else:  # the version that made the film, not the one that took the job
            assert manifest.worker_version == __version__
    finally:
        worker.stop()
