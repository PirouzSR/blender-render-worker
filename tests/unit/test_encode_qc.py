"""The parts of encoding and QC that work without FFmpeg."""

import struct

import pytest

from app.encode import ffmpeg_argv
from app.errors import JobError
from app.qc import THUMB_H, THUMB_W, _boxes, summarize


def box(kind: bytes, body: bytes = b"") -> bytes:
    return struct.pack(">I", len(body) + 8) + kind + body


def names(path):
    return [name for _, name in _boxes(path)]


def test_boxes_are_walked_into_the_track(tmp_path):
    film = tmp_path / "a.mp4"
    track = box(b"trak", box(b"edts", box(b"elst", b"\0" * 8)) + box(b"mdia", box(b"free")))
    film.write_bytes(box(b"ftyp", b"isom") + box(b"moov", track) + box(b"mdat", b"moov" * 5))
    assert names(film) == ["ftyp", "moov", "trak", "edts", "elst", "mdia", "mdat"]


@pytest.mark.parametrize("broken", [struct.pack(">I4s", 4, b"mdat"), struct.pack(">I4s", 900, b"mdat")])
def test_damaged_boxes_are_an_error_and_not_an_endless_loop(tmp_path, broken):
    film = tmp_path / "a.mp4"
    film.write_bytes(box(b"ftyp") + broken + b"\0" * 20)
    with pytest.raises(JobError) as error:
        names(film)
    assert error.value.code == "qc_unreadable"


def picture(luma: int) -> bytes:
    return bytes([luma]) * (THUMB_W * THUMB_H)


def test_picture_summary_tells_lost_frames_from_quiet_ones():
    paper, ink, lost = picture(235), bytes([30]) * THUMB_W, picture(0)
    good = ink + paper[THUMB_W:]
    seen = summarize(good + paper * 3 + good + lost + good)
    assert (seen.count, seen.change, seen.lost, seen.longest_blank) == (7, 235, 1, 3)
    assert (seen.first_blank, seen.last_blank) == (False, False)


def test_lines_of_the_paper_are_empty_and_faint_ink_is_not():
    paper = picture(235)
    assert summarize(bytes([235 - 16]) * THUMB_W + paper[THUMB_W:]).longest_blank == 1
    assert summarize(bytes([235 - 30]) * THUMB_W + paper[THUMB_W:]).longest_blank == 0


def test_a_caption_does_not_hide_an_empty_picture():
    for backdrop, caption, lost in ((235, 30, 0), (0, 235, 2)):
        canvas = bytearray(picture(backdrop))
        canvas[THUMB_W * 112 : THUMB_W * 124] = bytes([caption]) * (THUMB_W * 12)
        seen = summarize(bytes(canvas) * 2)
        assert (seen.change, seen.lost, seen.longest_blank) == (0, lost, 2)


def test_a_steady_wave_is_not_taken_for_a_still_picture():
    """60 s that repeat every 2.5 s: 24 equal steps would show the same moment 24 times."""
    period = [bytes([i * 4]) * (THUMB_W * THUMB_H) for i in range(60)]
    assert summarize(b"".join(period * 24)).change > 100
    assert summarize(period[9] * 1440).change == 0


def test_ffmpeg_arguments_hold_nothing_from_the_brief(settings, small, tmp_path):
    from app.models import ProductionBrief

    marker = "UNIQUEMARKER"
    small |= {"topic": marker, "script": f"{marker} text long enough", "job_id": "job-1"}
    argv = ffmpeg_argv(settings, ProductionBrief.model_validate(small), tmp_path, tmp_path / "o.mp4", captions=True)
    assert not [a for a in argv if marker in a]
