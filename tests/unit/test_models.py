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
