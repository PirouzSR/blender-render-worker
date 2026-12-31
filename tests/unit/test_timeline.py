"""The voice decides when something happens. These are the promises about it."""

import itertools
import json

import pytest

from app.errors import JobError
from app.models import MAX_DURATION_SECONDS, ProductionBrief
from app.sound import speech, timeline
from app.sound.records import Clip, Shape, Speech, SpokenScene
from lib import law


def shape(**changes):
    return Shape(**({"seconds": 8, "first": False, "final": False, "tone": False, "change": 0} | changes))


def spoken_film(brief, bold, seconds=lambda text: 0.065 * len(text)):
    """The timeline as if the voice needed this long for each sentence."""
    texts = speech.texts(brief, bold)
    scenes = []
    for text in texts:
        lengths = [seconds(s.caption) for s in text.sentences]
        speed = timeline.speed_for(text.shape, lengths)
        clips = [
            Clip(file="x.wav", sha256="", seconds=n / speed, marks=[n / speed * i / len(s.marks) for i in range(len(s.marks))])
            for n, s in zip(lengths, text.sentences, strict=True)
        ]  # fmt: skip
        scenes.append(SpokenScene(scene=text.scene, speed=speed, clips=clips))
    said = Speech(request_sha256="", voice="test", scenes=scenes)
    return timeline.build(brief, texts, said, [], "0" * 64, "pulse", 1)


@pytest.mark.parametrize("lengths", [[1.2], [1.2, 1.5], [1.0, 2.0, 1.5], [0.8, 0.8, 0.8, 0.8]])
@pytest.mark.parametrize("tone", [False, True])
@pytest.mark.parametrize("first", [False, True])
@pytest.mark.parametrize("spare", [0.0, 2.5])
def test_nothing_is_said_before_it_is_seen(lengths, tone, first, spare):
    for change in range(max(len(lengths) - 1, 1)):
        placed = timeline.arrange(shape(tone=tone, first=first, change=change), lengths, spare)
        ends = [start + length for start, length in zip(placed.starts, lengths, strict=True)]
        assert all(start >= end for end, start in zip(ends, placed.starts[1:], strict=False))
        assert placed.glide[0] >= placed.starts[change]
        if len(lengths) > 1:
            assert placed.glide[1] < placed.starts[-1]
        if first:
            assert placed.starts[0] < 0.3
        elif tone:
            assert placed.starts[0] > placed.join[1]  # first the tone, then the voice
        if tone:
            assert placed.join[1] <= placed.glide[0]
            assert len(lengths) == 1 or placed.starts[-1] - placed.glide[1] >= timeline.LISTEN - 1e-9
        assert placed.end > max(ends[-1], placed.glide[1])


def test_a_little_too_long_makes_the_voice_faster_and_no_more_than_allowed():
    fits = timeline.arrange(shape(), [2.0, 2.0]).end
    assert timeline.speed_for(shape(seconds=fits + 0.01), [2.0, 2.0]) == 1.0
    assert 1.0 < timeline.speed_for(shape(seconds=fits - 0.1), [2.0, 2.0]) < timeline.FASTEST
    assert timeline.speed_for(shape(seconds=fits - 2), [2.0, 2.0]) == timeline.FASTEST


@pytest.mark.parametrize(
    ("text", "chosen", "expected"),
    [
        ("The copy must arrive in time. Say it comes too late. It cancels.", None, 1),
        ("That delay becomes half a wave. It adds up.", None, 0),
        (
            "Wave A is noise. Add wave B. It is turned upside down.",
            None,
            1,
        ),  # a change in the last sentence is too late
        ("Only one sentence shifts.", None, 0),
        ("One is late. Two. Three. Four.", 3, 2),
    ],
)
def test_the_change_belongs_to_the_sentence_that_names_it(text, chosen, expected):
    assert timeline.change_sentence(text, chosen) == expected


def test_a_scene_gets_longer_when_its_text_needs_it(spoken, bold):
    brief = ProductionBrief.model_validate(spoken)
    film = spoken_film(brief, bold, lambda text: 0.15 * len(text))
    first, second = film.scenes
    assert first.seconds > 7
    assert first.speed == timeline.FASTEST
    assert film.warnings[0].startswith("scene 1 lasts ")
    assert "instead of 7 s" in film.warnings[0]
    assert second.start == pytest.approx(first.seconds)
    assert film.frames[-1][1] == round(film.seconds * brief.fps)
    assert all(b[0] == a[1] + 1 for a, b in itertools.pairwise(film.frames))
    for scene in film.scenes:
        assert scene.sentences[-1].end <= scene.start + scene.seconds


def test_a_few_hundredths_are_not_worth_a_longer_scene(spoken, bold):
    """The end of the scene is a little shorter then. Otherwise one more picture would come with a warning."""

    def film(seconds):
        spoken["scenes"][0]["duration_seconds"] = seconds
        spoken["duration_seconds"] = sum(scene["duration_seconds"] for scene in spoken["scenes"])
        return spoken_film(ProductionBrief.model_validate(spoken), bold, lambda text: 0.15 * len(text))

    needs = film(7).scenes[0].seconds
    seconds = needs - timeline.SLACK / 2
    assert film(seconds).warnings == []
    assert film(needs - 2 * timeline.SLACK).warnings != []


def test_a_film_that_gets_too_long_names_the_scene(spoken, bold):
    spoken["scenes"][0]["narration"] = "This sentence is long and goes on and on until everybody has left. " * 25
    with pytest.raises(JobError) as error:
        spoken_film(ProductionBrief.model_validate(spoken), bold)
    assert error.value.code == "narration_too_long"
    assert "scene 1 needs" in error.value.message
    assert str(MAX_DURATION_SECONDS) in error.value.message


def test_captions_follow_the_voice(spoken, bold):
    spoken["scenes"][0]["narration"] = (
        "Wave A is a tone that everybody knows from the test of an old television set. Now B gets late. It is gone."
    )
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    starts = [s.start for scene in film.scenes for s in scene.sentences]
    assert set(starts) <= {cue.start for cue in film.cues}
    assert len(film.cues) > len(starts)  # the long sentence has several
    assert all(a.end <= b.start + 1e-9 for a, b in itertools.pairwise(film.cues))
    for scene in film.scenes:
        inside = [c for c in film.cues if scene.start <= c.start < scene.start + scene.seconds]
        assert all(c.end <= scene.start + scene.seconds + 1e-9 for c in inside)
    words = " ".join(" ".join(cue.lines) for cue in film.cues)
    assert words == " ".join(scene["narration"] for scene in spoken["scenes"])


def test_sounds_come_with_what_they_belong_to(spoken, bold):
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    kinds = [event.kind for event in film.events]
    assert film.events[0].at < 0.5
    assert kinds.count("tick") == 3  # the points of the takeaway
    assert kinds.count("marker") == 1
    tone, last = film.scenes
    assert not [e for e in film.events if 0.1 < e.at < tone.seconds - 0.3]  # the tone speaks for itself
    first, end = film.frames[1]
    seen = first + round(law.POINT_FIRST * (end - first + 1))
    assert next(e.at for e in film.events if e.kind == "tick") == pytest.approx((seen - 1) / film.fps + 0.08)
    assert film.lift == pytest.approx(last.start)


def test_shares_are_those_of_the_picture():
    names = ("HOLD", "POINT_FIRST", "POINT_STEP", "CAVEAT_EXTRA")
    assert [getattr(timeline, n) for n in names] == [getattr(law, n) for n in names]


def test_without_a_voice_the_scenes_keep_their_length(spoken, bold):
    spoken["audio"] = {"voice": "none"}
    film = timeline.build(ProductionBrief.model_validate(spoken), [], None, [], None, "glass", 1)
    assert [scene.seconds for scene in film.scenes] == [7, 3]
    assert film.scenes[0].join[1] <= film.scenes[0].glide[0]
    assert film.warnings == []


def test_the_example_with_sound_fits(example, bold):
    film = spoken_film(ProductionBrief.model_validate(json.loads(json.dumps(example)) | {"audio": {}}), bold)
    assert film.warnings == []
