"""The voice decides when something happens. These are the promises about it."""

import copy
import itertools
import json

import pytest
from conftest import ROOT

from app.errors import JobError
from app.models import MAX_DURATION_SECONDS, ProductionBrief
from app.sound import speech, timeline
from app.sound.records import Clip, SceneText, Shape, Speech, SpokenScene
from lib import law


def shape(**changes):
    lead = timeline.OPENING if changes.get("first") else timeline.LEAD
    usual = {"seconds": 8, "lead": lead, "first": False, "final": False, "tone": False, "change": 0, "join": None}
    return Shape(**(usual | changes))


def one_scene(text, template="wave_pair", **scene):
    """The times of a wave scene that opens a film."""
    data = {"template": template, "duration_seconds": 20, "narration": text} | scene
    brief = {
        "job_id": "one-scene", "topic": "Test", "duration_seconds": 23, "script": "Only for a test.", "audio": {},
        "scenes": [data, {"template": "takeaway", "duration_seconds": 3, "narration": "That is all."}],
    }  # fmt: skip
    return ProductionBrief.model_validate(brief)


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
    for change in range(len(lengths)):
        placed = timeline.arrange(shape(tone=tone, first=first, change=change), lengths, spare)
        ends = [start + length for start, length in zip(placed.starts, lengths, strict=True)]
        assert all(start >= end for end, start in zip(ends, placed.starts[1:], strict=False))
        assert placed.starts[change] <= placed.glide[0]
        if change < len(lengths) - 1:
            assert placed.glide[1] < placed.starts[-1]
        if first:
            assert placed.starts[0] < 0.3
        elif tone:
            assert placed.starts[0] > placed.join[1]  # first the tone, then the voice
        if tone:
            assert placed.join[1] <= placed.glide[0]
        assert placed.end > max(ends[-1], placed.glide[1])


@pytest.mark.parametrize("change", [0, 1, 2])
def test_the_change_of_a_tone_is_heard(change):
    """Most of it happens while nobody speaks, and then the result sounds alone for a moment."""
    lengths = [2.0, 2.5, 1.5]
    placed = timeline.arrange(shape(tone=True, change=change), lengths)
    begin, end = placed.glide
    said = placed.starts[change] + lengths[change]
    assert placed.starts[change] < begin < said  # it starts with its sentence
    assert end - said > 0.6 * (end - begin)
    assert end - said >= 1.0
    if change < 2:
        assert placed.starts[change + 1] - end >= timeline.LISTEN - 1e-9


def test_two_tones_without_a_change_are_heard_before_the_voice():
    placed = timeline.arrange(shape(tone=True, change=None), [2.0])
    assert placed.starts[0] - placed.join[1] >= 0.75


def test_a_change_named_only_by_the_last_sentence_happens_inside_it():
    placed = timeline.arrange(shape(change=1), [2.0, 2.5])
    assert placed.starts[1] <= placed.glide[0]
    assert placed.glide[1] <= placed.starts[1] + 2.5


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
        ("Wave A is noise. Add wave B. It is turned upside down.", None, 2),
        ("One wave. Two waves. Silence.", None, 1),
        ("Only one sentence shifts.", None, 0),
        ("One is late. Two. Three. Four.", 3, 2),
    ],
)
def test_the_change_belongs_to_the_sentence_that_names_it(text, chosen, expected):
    assert timeline.change_sentence(text, chosen) == expected


@pytest.mark.parametrize(
    ("text", "sentence"),
    [
        ("Why is it quiet? Wave A is the noise. They add wave B, turned upside down. It is gone.", 2),
        ("How do two waves cancel? This is A. Here is B, moved by half. Gone.", None),  # the first one speaks of both
        ("A and B are two of them. B slides behind. Done.", None),
        ("It shifts. Then comes B. Done.", None),  # no change before the wave is there
    ],
)
def test_wave_b_comes_in_with_its_name(text, sentence):
    brief = one_scene(text)
    first = timeline.shapes(brief)[0]
    assert first.join == sentence
    if sentence is not None:
        placed = timeline.arrange(first, [2.0, 1.5, 2.5, 1.0])
        assert placed.join[0] == placed.starts[sentence]
        assert placed.join[1] <= placed.glide[0]


def test_only_the_first_waves_wait_for_their_name(spoken):
    text = "Why? Here is A. Here is B, and it moves. Done."
    spoken["scenes"][0] |= {"narration": text, "tone_hz": None}
    spoken["scenes"][1] = copy.deepcopy(spoken["scenes"][0]) | {"duration_seconds": 3}
    assert [s.join for s in timeline.shapes(ProductionBrief.model_validate(spoken))] == [2, None]


def test_a_film_about_sound_begins_with_its_sound(spoken, bold):
    opening = {"template": "wave_pair", "duration_seconds": 5, "narration": "Why is it quiet?"}
    spoken["scenes"].insert(0, opening)
    spoken["duration_seconds"] = 15
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    assert film.opening_hum == pytest.approx(film.scenes[0].sentences[0].start)
    assert film.opening_hum < 0.3
    for audio in ({"effects": False}, {"voice": "none"}):
        assert not timeline.has_opening_hum(ProductionBrief.model_validate(spoken | {"audio": audio}))
    del spoken["scenes"][0]
    assert not timeline.has_opening_hum(ProductionBrief.model_validate(spoken | {"duration_seconds": 10}))


def test_the_first_curves_are_drawn(spoken, bold):
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    assert [scene.draw for scene in film.scenes] == [timeline.DRAW, None]
    assert timeline.DRAW[1] < 1


def test_a_scene_gets_longer_when_its_text_needs_it(spoken, bold):
    brief = ProductionBrief.model_validate(spoken)
    film = spoken_film(brief, bold, lambda text: 0.17 * len(text))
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
        return spoken_film(ProductionBrief.model_validate(spoken), bold, lambda text: 0.17 * len(text))

    needs = film(7).scenes[0].seconds
    seconds = needs - timeline.SLACK / 2
    assert film(seconds).warnings == []
    assert film(needs - 2 * timeline.SLACK).warnings != []


def test_a_scene_ends_soon_after_its_last_word(spoken, bold):
    """Seconds in which nothing happens are where people leave."""
    spoken["scenes"][0]["duration_seconds"] = 20
    spoken["scenes"][1]["duration_seconds"] = 15
    spoken["duration_seconds"] = 35
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    first, last = film.scenes
    assert first.start + first.seconds - first.sentences[-1].end < 1.0
    # The caveat has to be read: it arrives last and needs at least a second and a half.
    assert 1.5 <= last.seconds - last.arrivals[-1] < 2.5
    assert film.frames[-1][1] == round(film.seconds * film.fps)
    assert "the film lasts" in film.warnings[0]
    assert "instead of 35 s" in film.warnings[0]
    spoken["audio"]["tighten"] = False
    assert [s.seconds for s in spoken_film(ProductionBrief.model_validate(spoken), bold).scenes] == [20, 15]


def test_no_film_gets_shorter_than_a_brief_may_ask_for(bold):
    brief = one_scene("Why?")
    brief.scenes[1].narration = "So."
    assert spoken_film(brief, bold).seconds >= 5


def test_scenes_without_narration_keep_their_length(spoken, bold):
    del spoken["scenes"][1]["narration"]
    assert spoken_film(ProductionBrief.model_validate(spoken), bold).scenes[1].seconds == 3


@pytest.mark.parametrize(
    ("text", "warned"),
    [
        ("Why is it quiet? It cancels.", False),
        ("Three wires, and none back. How? It cancels.", False),
        ("This is a tone. It moves. Why?", True),
    ],
)
def test_a_film_should_open_with_a_question(text, warned, bold):
    warnings = spoken_film(one_scene(text), bold).warnings
    assert any("open with a question" in warning for warning in warnings) == warned


def test_a_film_that_gets_too_long_names_the_scene(spoken, bold):
    spoken["scenes"][0]["narration"] = "This sentence is long and goes on and on until everybody has left. " * 25
    with pytest.raises(JobError) as error:
        spoken_film(ProductionBrief.model_validate(spoken), bold)
    assert error.value.code == "narration_too_long"
    assert "scene 1 needs" in error.value.message
    assert str(MAX_DURATION_SECONDS) in error.value.message


def test_captions_follow_the_voice(spoken, bold):
    spoken["scenes"][0]["narration"] = (
        "Is wave A the tone that everybody knows from the test of an old television set? Now B gets late. It is gone."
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


@pytest.mark.parametrize("gap", [0.05, 0.9, 1.25, 1.55])
def test_a_caption_never_blinks(gap, spoken, bold):
    """A caption that is gone for one picture looks like a fault."""
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    cues = [timeline.Cue(0.5, 1.5, ("a",)), timeline.Cue(1.5 + gap, 3.5, ("b",))]
    first, second = timeline._hold(cues, film.scenes)
    assert first.end == second.start


def test_a_caption_goes_when_nothing_follows_for_long(spoken, bold):
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    cues = [timeline.Cue(0.5, 1.5, ("a",)), timeline.Cue(3.4, 4.0, ("b",))]
    assert timeline._hold(cues, film.scenes)[0].end == pytest.approx(1.5 + timeline.CUE_STAYS)


def test_sounds_come_with_what_they_belong_to(spoken, bold):
    film = spoken_film(ProductionBrief.model_validate(spoken), bold)
    kinds = [event.kind for event in film.events]
    assert film.events[0].at < 0.5
    assert kinds.count("tick") == 3  # the points of the takeaway
    assert kinds.count("marker") == 1
    tone, last = film.scenes
    assert not [e for e in film.events if 0.1 < e.at < tone.seconds - 0.3]  # the tone speaks for itself
    ticks = [e.at for e in film.events if e.kind in ("tick", "marker")]
    assert ticks == pytest.approx([last.start + at + 0.08 for at in last.arrivals], abs=1 / film.fps)
    assert film.lift == pytest.approx(last.start)


@pytest.mark.parametrize(
    ("text", "with_sentence"),
    [
        ("Equal. Aligned. Opposite. And only here.", [0, 1, 2, 3]),  # one sentence each
        ("It needs this. Equal. Aligned. Opposite. And only here.", [1, 2, 3, 4]),
        ("It needs all of these things at once. And it works only here.", None),
        ("That is how it works in the end.", None),
    ],
)
def test_points_arrive_while_the_voice_speaks(text, with_sentence, spoken, bold):
    spoken["scenes"][1] |= {"narration": text, "duration_seconds": 12}
    spoken["duration_seconds"] = 19
    last = spoken_film(ProductionBrief.model_validate(spoken), bold).scenes[1]
    starts = [s.start - last.start for s in last.sentences]
    assert len(last.arrivals) == 4
    assert all(b - a >= 0.3 - 1e-9 for a, b in itertools.pairwise(last.arrivals))
    assert starts[0] <= last.arrivals[0] + 1e-9
    assert last.arrivals[-1] < last.sentences[-1].end - last.start
    if with_sentence:
        assert last.arrivals == pytest.approx([starts[i] for i in with_sentence])


def waves(start, end, seconds=5, **more):
    params = {"phase_start_deg": start, "phase_end_deg": end}
    return {"template": "resultant_wave", "duration_seconds": seconds, "params": params} | more


@pytest.mark.parametrize(
    ("scenes", "audio", "expected"),
    [
        ([waves(0, 90), waves(0, 180), waves(180, 90)], {}, 2),  # the sum vanishes
        ([waves(0, 60), waves(180, 180), waves(0, 90)], {}, 2),  # it is gone from the start on
        ([waves(0, 180), waves(0, 90)], {"key_scene": 2}, 2),
        ([waves(0, 180, tone_hz=440), waves(0, 90)], {}, 2),  # no music during a tone
    ],
)
def test_the_music_lifts_at_the_key_moment(scenes, audio, expected):
    seconds = sum(s["duration_seconds"] for s in scenes) + 3
    brief = ProductionBrief.model_validate(
        {
            "job_id": "lift-001", "topic": "Test", "duration_seconds": seconds, "script": "Only for a test.",
            "audio": {"voice": "none"} | audio,
            "scenes": [*scenes, {"template": "takeaway", "duration_seconds": 3}],
        }
    )  # fmt: skip
    film = timeline.build(brief, [], None, [], None, "glass", 1)
    scene = film.scenes[expected - 1]
    assert film.lift == pytest.approx(scene.start + (scene.glide[1] if scene.glide else 0))


def test_shapes_survive_the_way_to_the_voice(spoken, bold):
    for text in speech.texts(ProductionBrief.model_validate(spoken), bold):
        assert SceneText.model_validate_json(text.model_dump_json()) == text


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
    """An older brief gets a voice: it works, and the author hears what to do better."""
    film = spoken_film(ProductionBrief.model_validate(example | {"audio": {}}), bold)
    assert len(film.warnings) == 2
    assert "the film lasts" in film.warnings[0]
    assert "question" in film.warnings[1]


def test_the_example_about_sound_is_exemplary(bold):
    data = json.loads((ROOT / "examples/tone_job.json").read_text(encoding="utf-8"))
    film = spoken_film(ProductionBrief.model_validate(data), bold)
    assert film.warnings == []
    assert film.scenes[0].tone
