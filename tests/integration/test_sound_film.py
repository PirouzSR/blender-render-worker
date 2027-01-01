"""Whole films with sound: stand-ins for Blender and the voice, real mixer, FFmpeg and QC."""

import copy
import json
import subprocess
import time
from dataclasses import replace

import numpy as np
import pytest
from conftest import needs_ffmpeg, wait_for, wait_until_done

from app.models import JobStatus, ProductionBrief
from app.sound import dsp
from app.worker import Worker

pytestmark = needs_ffmpeg


@pytest.fixture
def run(settings, spoken):
    workers = []

    def start(changes=None, **settings_changes):
        worker = Worker(replace(settings, **settings_changes))
        workers.append(worker)
        worker.start()
        brief = ProductionBrief.model_validate(spoken | (changes or {}))
        worker.submit(brief)
        return wait_until_done(worker, brief.job_id, 60), worker.store.job_dir(brief.job_id)

    yield start
    for worker in workers:
        worker.stop()


def decoded(folder):
    argv = ["ffmpeg", "-v", "error", "-i", str(folder / "exports/final.mp4"), "-map", "0:a", "-f", "f32le", "-"]
    raw = subprocess.run(argv, capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<f4").reshape(-1, 2).astype(float)


def plan_of(folder):
    return json.loads((folder / "plan.json").read_text())


def test_film_with_everything(run, voice):
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert manifest.warnings == []
    assert voice.calls == 1
    audio = manifest.audio
    assert (audio.voice, audio.voice_model, audio.music, audio.effects) == ("narrator", "fake voice", "pulse", True)
    assert audio.music_key
    assert audio.music_seed
    assert audio.music_bpm > 60
    assert audio.tones_hz == [1000]
    assert audio.lufs == pytest.approx(-14, abs=1)
    assert audio.true_peak_dbtp <= -1.5
    assert audio.scenes[0].spoken == "Is wave A a tone? Now B gets late. It is gone."
    assert audio.scenes[0].speech_start < 0.3
    assert "timeline" in {a.kind for a in manifest.artifacts}
    checks = {c["name"]: c["passed"] for c in json.loads((folder / "qc.json").read_text())["checks"]}
    assert checks["tone_scene_1"]
    assert checks["speech_in_scenes"]
    assert checks["speech_on_time"]
    # The encoder's delay is made up for: the voice is in the file where the mixer put it.
    film, mix = decoded(folder), dsp.read_wav(folder / "audio/mix.wav")
    count = min(len(film), len(mix))
    assert np.abs(film[:count] - mix[:count]).mean() < 0.01
    # The picture gets the times of the voice.
    timing = plan_of(folder)["scenes"][0]["timing"]
    timeline = json.loads((folder / "audio/timeline.json").read_text())
    assert timing["glide"] == timeline["scenes"][0]["glide"]
    assert timing["glide"][0] >= timeline["scenes"][0]["sentences"][1]["start"]
    assert timing["glide"][1] < timeline["scenes"][0]["sentences"][2]["start"]


def test_long_narration_makes_a_longer_film(run, voice):
    voice.faults(seconds_per_letter=0.16)
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert "scene 1 lasts " in manifest.warnings[0]
    scene = manifest.audio.scenes[0]
    assert (scene.asked_seconds, scene.speed) == (7, 1.06)
    assert scene.seconds > 7
    assert manifest.audio.duration_seconds > 10
    assert manifest.progress.frames_total == round(manifest.audio.duration_seconds * 24)
    srt = (folder / "exports/captions.srt").read_text()
    assert "Now B gets late." in srt


def test_too_long_narration_fails_before_the_render(run, voice, blender):
    voice.faults(seconds_per_letter=2)
    manifest, _ = run()
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "narration_too_long")
    assert "scene 1" in manifest.error.message
    assert blender.calls == []


@pytest.mark.parametrize(
    "audio",
    [
        {"voice": "none"},
        {"voice": "none", "music": "none"},
        {"music": "none", "effects": False},
        {"voice": "none", "music": "none", "effects": False},
        {"tighten": False, "key_scene": 2},
    ],
)
def test_every_choice_makes_a_film(run, voice, audio):
    manifest, folder = run({"audio": audio})
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert voice.calls == (0 if audio.get("voice") == "none" else 1)
    assert manifest.audio.music == (None if audio.get("music") == "none" else manifest.audio.music)
    assert np.abs(decoded(folder)).max() > 0.01


def test_a_film_may_be_silent_on_request(run, spoken):
    scenes = copy.deepcopy(spoken["scenes"])
    del scenes[0]["tone_hz"]
    manifest, folder = run({"audio": {"voice": "none", "music": "none", "effects": False}, "scenes": scenes})
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert not decoded(folder).any()
    assert (manifest.audio.lufs, manifest.audio.true_peak_dbtp) == (None, None)
    report = json.loads((folder / "qc.json").read_text())
    assert report["passed"]
    assert (report["lufs"], report["true_peak_dbtp"]) == (None, None)


def test_bad_sound_fails_before_the_render(run, blender, monkeypatch):
    """Not after it: the render takes an hour, the mix seconds."""
    monkeypatch.setattr("app.sound.check.LOUDNESS_ROOM", 0.0)
    manifest, folder = run()
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "mix_failed")
    assert "loudness: -1" in manifest.error.message
    assert blender.calls == []
    assert (folder / "audio/mix.wav").exists()


def test_what_may_sound_wrong_is_said(run, spoken):
    scenes = copy.deepcopy(spoken["scenes"])
    scenes[1]["narration"] = "Only the NAVE works here."
    manifest, _ = run({"scenes": scenes})
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert [w for w in manifest.warnings if "scene 2" in w and "NAVE" in w and "audio.pronunciations" in w]


def test_a_brief_without_audio_is_silent_and_drawn_as_before(run, voice, spoken):
    scenes = copy.deepcopy(spoken["scenes"])
    del scenes[0]["tone_hz"]
    manifest, folder = run({"audio": None, "scenes": scenes})
    assert manifest.status is JobStatus.SUCCEEDED
    assert manifest.audio is None
    assert voice.calls == 0
    assert not (folder / "audio").exists()
    assert all("timing" not in scene for scene in plan_of(folder)["scenes"])
    assert not decoded(folder).any()


def test_a_stumbling_voice_gets_a_second_chance(run, voice):
    voice.faults(runs=["crash"])
    manifest, _ = run()
    assert manifest.status is JobStatus.SUCCEEDED
    assert voice.calls == 2


def test_a_broken_voice_fails_the_job_with_its_reason(run, voice, blender):
    voice.faults(runs=["crash", "crash"])
    manifest, _ = run()
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "voice_failed")
    assert "the model is broken" in manifest.error.message
    assert blender.calls == []


@pytest.mark.parametrize(
    ("fault", "reason"), [("hang", "said nothing new for 1 s, a quarter of"), ("slow", "did not finish within 4 s")]
)
def test_a_hanging_voice_does_not_hang_the_worker(run, voice, fault, reason):
    voice.faults(runs=[fault])
    began = time.monotonic()
    manifest, _ = run(speech_timeout_s=4)
    assert (manifest.status, manifest.error.code) == (JobStatus.FAILED, "voice_timeout")
    assert reason in manifest.error.message
    assert "SPEECH_TIMEOUT_SECONDS" in manifest.error.message
    assert time.monotonic() - began < 30


def test_a_full_disk_is_not_the_fault_of_the_voice(run, voice, monkeypatch):
    """The job waits for space and then goes on."""
    monkeypatch.setattr("app.worker._RETRY_S", 0.2)
    voice.faults(runs=["full", "full"])
    manifest, folder = run()
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert voice.calls == 3
    assert "attempt 1 to speak failed" not in (folder / "worker.log").read_text()


def test_a_voice_that_was_ill_is_tried_again(settings, spoken, voice, monkeypatch):
    monkeypatch.setattr("app.worker._VOICE_RETRY_S", 0.2)
    voice.faults(missing=True)
    worker = Worker(settings)
    worker.start()
    try:
        wait_for(lambda: worker.diagnostics.voice.state == "unavailable")
        assert any("voice" in problem for problem in worker.diagnostics.problems)
        voice.faults()
        wait_for(lambda: worker.diagnostics.voice.state == "available")
        assert worker.diagnostics.problems == [p for p in worker.diagnostics.problems if "voice" not in p]
        assert worker.diagnostics.voice.model == "fake voice"
    finally:
        worker.stop()


def test_a_narration_proves_that_the_voice_works(settings, spoken, voice):
    voice.faults(missing=True)
    worker = Worker(settings)
    worker.start()
    try:
        wait_for(lambda: worker.diagnostics.voice.state == "unavailable")
        brief = ProductionBrief.model_validate(spoken)
        worker.submit(brief)
        assert wait_until_done(worker, brief.job_id, 60).status is JobStatus.SUCCEEDED
        assert worker.diagnostics.voice.state == "available"
    finally:
        worker.stop()


def test_after_a_restart_nothing_is_spoken_or_mixed_twice(settings, spoken, voice, blender):
    brief = ProductionBrief.model_validate(spoken)
    blender.faults(slow=0.02)
    first = Worker(settings)
    first.start()
    first.submit(brief)
    folder = first.store.job_dir(brief.job_id)
    wait_for(lambda: first.store.load(brief.job_id).progress.frames_done > 5)
    first.stop()
    kept = {p.name: p.read_bytes() for p in (folder / "audio").iterdir()}
    assert {"speech.json", "timeline.json", "mix.json", "mix.wav", "voice.wav"} <= set(kept)
    blender.faults()
    second = Worker(settings)
    second.start()
    try:
        manifest = wait_until_done(second, brief.job_id, 60)
    finally:
        second.stop()
    assert manifest.status is JobStatus.SUCCEEDED, manifest.error
    assert voice.calls == 1
    assert {name: (folder / "audio" / name).read_bytes() for name in kept} == kept
    log = (folder / "worker.log").read_text()
    assert "already spoken" in log
    assert "already mixed" in log


def test_damaged_speech_is_spoken_again(settings, spoken, voice, blender):
    brief = ProductionBrief.model_validate(spoken)
    blender.faults(slow=0.02)
    first = Worker(settings)
    first.start()
    first.submit(brief)
    folder = first.store.job_dir(brief.job_id)
    wait_for(lambda: first.store.load(brief.job_id).progress.frames_done > 5)
    first.stop()
    (folder / "audio/scene01_01.wav").write_bytes(b"half")
    blender.faults()
    second = Worker(settings)
    second.start()
    try:
        assert wait_until_done(second, brief.job_id, 60).status is JobStatus.SUCCEEDED
    finally:
        second.stop()
    assert voice.calls == 2
