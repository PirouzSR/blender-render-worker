import itertools

import pytest
from pydantic import ValidationError

from app.models import ProductionBrief
from app.worker import thumbnail_frame


def test_example_is_valid(example):
    brief = ProductionBrief.model_validate(example)
    assert brief.total_frames == 840
    assert brief.scene_frames() == [(1, 360), (361, 660), (661, 840)]


@pytest.mark.parametrize(
    "job_id",
    ["../../etc", "a/b", "..", ".hidden", "-flag", "ab", "a" * 81, "job 1", "job\n", "job\x00", "jöb-1", ""],
)
def test_job_id_can_never_be_a_path(small, job_id):
    with pytest.raises(ValidationError):
        ProductionBrief.model_validate(small | {"job_id": job_id})


@pytest.mark.parametrize(
    "change",
    [
        {"ffmpeg_args": "-vf x"},
        {"output_path": "/etc/passwd"},
        {"resolution": [3840, 2160]},
        {"resolution": [1080, 1080]},
        {"resolution": [1080]},
        {"fps": 29},
        {"fps": 1000},
        {"duration_seconds": 100, "scenes": [{"template": "wave_pair", "duration_seconds": 50}] * 2},
        {"duration_seconds": 6},
        {"duration_seconds": float("nan")},
        {"aspect_ratio": "16:9"},
        {"scenes": []},
        {"scenes": [{"template": "python", "duration_seconds": 5}]},
        {"scenes": [{"template": "../wave_pair", "duration_seconds": 5}]},
        {"scenes": [{"template": "wave_pair", "duration_seconds": 5, "script": "import os"}]},
        {"scenes": [{"template": "wave_pair", "duration_seconds": 5, "params": {"amplitude_a": 9}}]},
        {"scenes": [{"template": "wave_pair", "duration_seconds": 5, "params": {"headline": "a\nb"}}]},
        {"scenes": [{"template": "wave_pair", "duration_seconds": 5, "params": {"headline": "x" * 49}}]},
        {"scenes": [{"template": "takeaway", "duration_seconds": 5, "params": {"points": ["a\x07"]}}]},
        {"scenes": [{"template": "takeaway", "duration_seconds": 5, "params": {"points": []}}]},
        {"scenes": [{"template": "wave_pair", "duration_seconds": 0.5}] * 10},
        {"duration_seconds": 13, "scenes": [{"template": "wave_pair", "duration_seconds": 1}] * 13},
        {"script": "x" * 12_001},
        {"sources": ["file:///etc/passwd"]},
        {"sources": ["javascript:alert(1)"]},
    ],
)
def test_rejects_what_is_not_in_the_contract(small, change):
    with pytest.raises(ValidationError):
        ProductionBrief.model_validate(small | change)


@pytest.mark.parametrize(
    "audio",
    [
        {"effects": "yes"},
        {"voice": "/models/other.onnx"},
        {"voice": "af_heart"},
        {"music": "https://example.org/a.mp3"},
        {"music": "../track"},
        {"effects": "loud"},
        {"command": "rm"},
        {"tighten": "no"},
        {"key_scene": 0},
        {"key_scene": True},
        {"key_scene": "last"},
        {"pronunciations": [{"word": "a b", "say": "x"}]},
        {"pronunciations": [{"word": "x", "say": "[[f]]"}]},
        {"pronunciations": [{"word": "x", "say": "a1"}]},
        {"pronunciations": [{"word": "x", "say": "x" * 61}]},
        {"pronunciations": [{"word": "Sin", "say": "sine"}, {"word": "sin", "say": "sin"}]},
        {"pronunciations": [{"word": f"w{i}", "say": "x"} for i in range(21)]},
    ],
)
def test_audio_takes_plain_choices_only(spoken, audio):
    with pytest.raises(ValidationError):
        ProductionBrief.model_validate(spoken | {"audio": audio})


@pytest.mark.parametrize(
    ("scene", "changes", "message"),
    [
        (0, {"tone_hz": 19}, "tone_hz"),
        (0, {"tone_hz": 16_001}, "tone_hz"),
        (1, {"tone_hz": 1000}, "tone_hz"),  # a takeaway has no wave
        (0, {"change_sentence": 4}, "change_sentence is 4, but there are 3 sentence"),
        (0, {"change_sentence": 0}, "change_sentence"),
        (0, {"narration": "word " * 70}, "more than 300 characters"),
    ],
)
def test_rejects_sound_that_makes_no_sense(spoken, scene, changes, message):
    spoken["scenes"][scene] |= changes
    with pytest.raises(ValidationError, match=message):
        ProductionBrief.model_validate(spoken)


def test_tone_and_voice_need_their_counterparts(spoken):
    with pytest.raises(ValidationError, match="scene 1 has a tone_hz, but the brief has no audio"):
        ProductionBrief.model_validate(spoken | {"audio": None})
    for scene in spoken["scenes"]:
        del scene["narration"]
    with pytest.raises(ValidationError, match="needs a narration"):
        ProductionBrief.model_validate(spoken)
    assert not ProductionBrief.model_validate(spoken | {"audio": {"voice": "none"}}).narrated


def test_older_briefs_keep_their_fingerprint(example):
    """A job sent again after the update must be recognised. The value is the one of version 0.2.0."""
    fingerprint = ProductionBrief.model_validate(example).fingerprint()
    assert fingerprint == "7b0650d2d709110b7618212e892ed754d078735ba87d3b793ad2aaadbbb057ec"
    assert ProductionBrief.model_validate(example | {"audio": {}}).fingerprint() != fingerprint


def test_moods_have_a_composer():
    from app.models import MOODS
    from app.sound.music import _MOODS

    assert tuple(_MOODS) == MOODS


def test_scene_frames_do_not_drift(small):
    third = 5 / 3
    small["scenes"] = [{"template": "wave_pair", "duration_seconds": third}] * 3
    ranges = ProductionBrief.model_validate(small).scene_frames()
    assert ranges[0][0] == 1
    assert ranges[-1][1] == 120
    assert all(b[0] == a[1] + 1 for a, b in itertools.pairwise(ranges))


@pytest.mark.parametrize(("seconds", "expected"), [([5, 5], 60), ([4, 4, 4], 48), ([2, 6, 2], 120), ([5, 5.5], 186)])
def test_thumbnail_is_never_taken_from_a_fade(small, seconds, expected):
    small["scenes"] = [{"template": "wave_pair", "duration_seconds": s} for s in seconds]
    brief = ProductionBrief.model_validate(small | {"duration_seconds": sum(seconds)})
    assert thumbnail_frame(brief) == expected


def test_only_a_really_still_film_may_stand_still(small):
    still = {"cycles_per_second": 0, "phase_start_deg": 90, "phase_end_deg": 90}
    for params, expected in ((still, True), (still | {"phase_end_deg": 91}, False), ({}, False)):
        small["scenes"] = [{"template": "wave_pair", "duration_seconds": 5, "params": params}]
        assert ProductionBrief.model_validate(small).motionless is expected


def test_fingerprint_ignores_order_but_not_content(small):
    same = dict(reversed(list(small.items())))
    first = ProductionBrief.model_validate(small).fingerprint()
    assert ProductionBrief.model_validate(same).fingerprint() == first
    assert ProductionBrief.model_validate(small | {"seed": 1}).fingerprint() != first
    later = {"state": "approved", "approved_at": "2027-01-01T00:00:00Z"}
    assert ProductionBrief.model_validate(small | {"approval": later}).fingerprint() == first


def test_the_key_scene_must_exist(spoken):
    spoken["audio"]["key_scene"] = 2
    assert ProductionBrief.model_validate(spoken).audio.key_scene == 2
    spoken["audio"]["key_scene"] = 3
    with pytest.raises(ValidationError, match=r"audio.key_scene is 3, but there are 2 scene"):
        ProductionBrief.model_validate(spoken)


def test_the_last_sentence_may_name_the_change(spoken):
    spoken["scenes"][0]["change_sentence"] = 3
    assert ProductionBrief.model_validate(spoken).scenes[0].change_sentence == 3
