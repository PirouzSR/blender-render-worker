"""Meters, tones, music and mix. Nobody can hear in a test, so everything here is measured."""

import hashlib
import itertools

import numpy as np
import pytest

from app.models import MOODS
from app.sound import check, dsp, effects, mixer, music, tones
from app.sound.records import RATE, Event, Mix, SceneTimes, Sentence, Timeline, Tone
from lib import law


def seconds(length: float) -> np.ndarray:
    return np.arange(round(length * RATE)) / RATE


def sine(hz: float, level: float, length: float = 3.0) -> np.ndarray:
    return level * np.sin(2 * np.pi * hz * seconds(length))


# --- meters and filters -------------------------------------------------------------------------


def test_loudness_of_the_reference_tone():
    """BS.1770: a tone of 997 Hz with a peak of -20 dB on both sides has -20 LUFS."""
    tone = sine(997, 0.1)
    assert dsp.loudness(tone) == pytest.approx(-20, abs=0.05)
    assert dsp.loudness(np.stack([tone, tone], axis=1)) == pytest.approx(-20, abs=0.05)


def test_pauses_do_not_count_as_quiet():
    tone = sine(997, 0.1)
    assert dsp.loudness(np.concatenate([tone, np.zeros(9 * RATE)])) == pytest.approx(-20, abs=0.4)


def test_true_peak_sees_what_lies_between_the_samples():
    tone = 0.5 * np.sin(2 * np.pi * 12_000 * seconds(1) + np.pi / 4)
    assert dsp.db(np.abs(tone).max()) == pytest.approx(-9.03, abs=0.01)
    assert dsp.true_peak(tone) == pytest.approx(-6.02, abs=0.15)


def test_limiter_keeps_its_ceiling_and_leaves_quiet_sound_alone():
    noise = np.random.default_rng(1).standard_normal(RATE * 2) * 0.3
    assert dsp.true_peak(dsp.limit(noise, -6)) <= -5.9
    quiet = noise * 0.01
    assert dsp.limit(quiet, -6) is quiet


def test_a_filter_does_not_shift_a_sound():
    click = np.zeros(RATE)
    click[RATE // 2] = 1
    for filtered in (dsp.band(click, 500, 4000), dsp.lowpass(click, 2000)):
        assert int(np.argmax(np.abs(filtered))) == RATE // 2


def test_a_wav_file_keeps_the_sound(tmp_path):
    sound = np.random.default_rng(1).uniform(-1, 1, (1000, 2))
    dsp.write_wav(tmp_path / "a.wav", sound)
    assert np.abs(dsp.read_wav(tmp_path / "a.wav") - sound).max() < 1e-6


def test_what_does_not_fit_on_a_track_is_left_out():
    track = np.zeros(RATE)
    dsp.add(track, np.ones(RATE), -0.5)
    dsp.add(track, np.ones(RATE), 0.75)
    dsp.add(track, np.ones(RATE), 5)
    assert track.sum() == RATE // 2 + RATE // 4


# --- tones --------------------------------------------------------------------------------------


def scene(hz=1000.0, a=1.0, b=1.0, start=180.0, end=216.0, **changes) -> SceneTimes:
    tone = Tone(hz=hz, a=a, b=b, phase_start_deg=start, phase_end_deg=end)
    times = {"scene": 1, "start": 0, "asked_seconds": 6, "seconds": 6, "speed": None, "join": (0.75, 1.15)}
    return SceneTimes(**(times | {"glide": (2, 3.5), "tone": tone, "sentences": []} | changes))


@pytest.mark.parametrize(
    ("a", "b", "start", "end"), [(1, 1, 180, 216), (1, 0.6, 0, 180), (0.5, 1, 180, 360), (1, 1, 90, -90)]
)
def test_ear_and_picture_follow_the_same_line(a, b, start, end):
    times = scene(a=a, b=b, start=start, end=end)
    for t in np.linspace(0, 6, 61):
        share = law.part_done(t, times.join)
        phase = np.radians(start + (end - start) * law.part_done(t, times.glide))
        drawn = law.resultant_amplitude(a, b * share, phase)
        assert float(tones.height(times, np.array([t]))[0]) == pytest.approx(drawn, abs=1e-9)


def test_a_tone_changes_only_as_the_sum_does():
    for end, left in ((183.6, 0.0628), (216, 0.618), (360, 2.0)):
        times = scene(end=end)
        sound = tones.sound(times)
        alone, after = (tones.measured(sound[int(x * RATE) : int(y * RATE)], 1000) for x, y in ((0.2, 0.7), (4, 5)))
        assert after / alone == pytest.approx(left, abs=0.002)


def test_a_low_tone_can_be_heard_on_a_phone():
    low = tones.sound(scene(hz=100))
    bare = low.copy()
    alone = slice(int(0.2 * RATE), int(0.7 * RATE))
    one = sine(100, 1.0, 0.5)
    one *= dsp.gain(dsp.momentary(low[alone]) - dsp.momentary(one))
    assert dsp.momentary(check.phone(low)[alone]) > dsp.momentary(check.phone(one)) + 15
    assert np.array_equal(low, bare)


def test_every_part_of_a_hum_is_late_by_the_same_time():
    """Upside down and 0.1 ms late: 180 + 3.6 degrees at 100 Hz, and for the part at 300 Hz three times as late."""
    times = scene(hz=100, end=183.6)
    after = tones.sound(times)[int(4 * RATE) : int(5 * RATE)]
    alone = tones.sound(times)[int(0.2 * RATE) : int(0.7 * RATE)]
    for k in tones.partials(100):
        expected = 2 * abs(np.sin(np.pi * k * 100 * 0.0001))
        ratio = tones.measured(after, 100 * k) / tones.measured(alone, 100 * k)
        assert ratio == pytest.approx(expected, abs=0.005)


@pytest.mark.parametrize("hz", [20, 60, 100, 299, 300, 1000, 3000, 5000, 10_000, 16_000])
def test_no_tone_is_unpleasantly_loud(hz):
    sound = tones.sound(scene(hz=hz, end=360))
    assert dsp.momentary(sound) == pytest.approx(tones.comfortable(hz), abs=0.6)
    assert dsp.true_peak(sound) < -8
    assert abs(sound[0]) < 1e-6
    assert abs(sound[-1]) < 1e-3


# --- effects and music --------------------------------------------------------------------------


def test_effects_are_quiet_and_start_when_they_should():
    events = [Event(at=1 + i, kind=kind) for i, kind in enumerate(effects.LEVELS)]
    track = effects.track(events, 8 * RATE)
    assert dsp.true_peak(track) < effects.TOP_DB + 0.5
    for event in events:
        after = track[round(event.at * RATE) : round((event.at + 0.4) * RATE)]
        assert dsp.momentary(after) > -40, event.kind
        assert not track[round((event.at - 0.1) * RATE) : round(event.at * RATE)].any()


@pytest.mark.parametrize("mood", MOODS)
def test_music_has_the_length_the_level_and_a_clean_end(mood):
    piece = music.compose(20, 12.5, 7, mood)
    assert piece.sound.shape == (20 * RATE, 2)
    assert np.isfinite(piece.sound).all()
    assert dsp.loudness(piece.sound) == pytest.approx(-20, abs=1)
    level = dsp.levels(piece.sound.mean(axis=1), 100)
    assert level[0] > -40  # it is there from the first picture on
    assert level[-1] < -60
    assert dsp.loudness(piece.sound) - dsp.loudness(piece.sound.mean(axis=1)) < 0.5  # one loudspeaker loses nothing
    before, after = piece.sound[6 * RATE : 12 * RATE], piece.sound[round(12.5 * RATE) : 17 * RATE]
    assert dsp.loudness(after) > dsp.loudness(before) + 1  # the lift


@pytest.mark.parametrize("mood", MOODS)
def test_music_keeps_out_of_the_way_of_consonants(mood):
    power = np.abs(np.fft.rfft(music.compose(20, 12.5, 7, mood).sound.mean(axis=1))) ** 2
    hz = np.fft.rfftfreq(20 * RATE, 1 / RATE)
    assert power[(hz > 1000) & (hz < 4000)].sum() < 0.1 * power.sum()


def test_every_film_gets_music_of_its_own():
    def tune(seed, mood="pulse"):
        return hashlib.sha256(np.round(music.compose(8, 5, seed, mood).sound, 9).tobytes()).hexdigest()

    seeds = [music.seed_for(f"film-{i:03d}") for i in range(300)]
    assert len(set(seeds)) == 300
    assert {music.mood_for(seed) for seed in seeds} == set(MOODS)
    assert tune(seeds[0]) == tune(seeds[0])  # the same after a restart
    assert len({tune(seed) for seed in seeds[:12]}) == 12


@pytest.mark.parametrize(("length", "lift"), [(5, 1.0), (5, 4.5), (10, 0.3), (90, 80)])
def test_music_for_short_and_long_films(length, lift):
    for mood in MOODS:
        assert len(music.compose(length, lift, 3, mood).sound) == length * RATE


# --- mix ----------------------------------------------------------------------------------------


def hum(length: float) -> np.ndarray:
    t = seconds(length)
    parts = sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((190, 380, 760, 1520, 3040), 1))
    return dsp.edges(0.1 * parts * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)), 0.02, 0.03)


@pytest.fixture
def film(tmp_path):
    """A scene with a tone and one without. Each sentence is a hum."""

    def sentence(name, start, length):
        dsp.write_wav(tmp_path / name, hum(length))
        return Sentence(text="x", spoken="x", start=start, end=start + length, file=name)

    first = scene(sentences=[sentence("1.wav", 1.3, 1.5), sentence("2.wav", 4.4, 1.0)], speed=1.0)
    second = SceneTimes(
        scene=2, start=6, asked_seconds=6, seconds=6, speed=1.0, join=None, glide=None, tone=None,
        sentences=[sentence("3.wav", 6.4, 1.5), sentence("4.wav", 9.4, 1.6)],
    )  # fmt: skip
    timeline = Timeline(
        brief_sha256="", speech_sha256="", warnings=[], fps=24, frames=[(1, 144), (145, 288)], scenes=[first, second], cues=[],
        events=[Event(at=0.03, kind="stroke"), Event(at=5.8, kind="page")], lift=6, music="pulse", music_seed=5,
    )  # fmt: skip
    return tmp_path, timeline


def heard(folder, timeline, change=lambda sound, voice: sound):
    sound, voice, target, about = mixer.mix(folder, timeline)
    record = Mix(timeline_sha256="", files={}, lufs=0, true_peak_dbtp=0, target_lufs=target, music=about)
    sound = change(sound, voice)
    return check.listen(timeline, record, sound, voice, dsp.loudness(sound), dsp.true_peak(sound))


def test_a_good_mix_passes(film):
    result = heard(*film)
    assert [c for c in result.checks if not c[1]] == []
    assert {name for name, *_ in result.checks} == {
        "loudness", "true_peak", "no_clipping", "speech_in_scenes", "speech_on_time", "no_long_silence", "tone_scene_1",
    }  # fmt: skip
    assert result.warnings == []


@pytest.mark.parametrize(
    ("fault", "check_name"),
    [
        (lambda sound, voice: sound * 0.5, "loudness"),
        (lambda sound, voice: np.where(np.arange(len(sound))[:, None] == 9000, 1.0, sound), "no_clipping"),
        (lambda sound, voice: sound * 3, "true_peak"),
        (lambda sound, voice: sound - np.where(np.arange(len(voice)) > 6 * RATE, voice, 0)[:, None], "speech_in_scenes"),
        (lambda sound, voice: np.roll(sound, 2000, axis=0), "speech_on_time"),
        (lambda sound, voice: sound * (np.arange(len(sound)) < 9 * RATE)[:, None], "no_long_silence"),
        (lambda sound, voice: sound * (1 + (np.arange(len(sound)) > 3 * RATE))[:, None] / 1.8, "tone_scene_1"),
    ],
)  # fmt: skip
def test_every_fault_of_the_sound_is_found(film, fault, check_name):
    failed = {name for name, passed, *_ in heard(*film, fault).checks if not passed}
    assert check_name in failed


def test_music_makes_room(film):
    _, timeline = film
    bed, about = mixer._bed(timeline, round(timeline.seconds * RATE), voice=True)
    assert about["mood"] == "pulse"
    assert not np.abs(bed[round(0.1 * RATE) : round(5.9 * RATE)]).max() > 1e-3  # only the tone
    under, between = bed[round(6.6 * RATE) : round(7.9 * RATE)], bed[round(8.5 * RATE) : round(9.1 * RATE)]
    assert dsp.loudness(under) < -28
    assert dsp.loudness(between) > dsp.loudness(under) + 4


def test_a_film_without_a_voice_gets_the_music_to_the_front(film):
    folder, timeline = film
    scenes = [s.model_copy(update={"sentences": []}) for s in timeline.scenes]
    result = heard(folder, timeline.model_copy(update={"scenes": scenes}))
    assert [c for c in result.checks if not c[1]] == []


def test_a_few_strokes_are_not_blown_up(film):
    folder, timeline = film
    second = [timeline.scenes[1].model_copy(update={"sentences": [], "start": 0.0})]
    quiet = timeline.model_copy(
        update={"scenes": second, "music": None, "frames": [(1, 144)], "events": timeline.events[:1]}
    )
    sound, _, target, about = mixer.mix(folder, quiet)
    assert (target, about) == (None, None)
    assert dsp.true_peak(sound) < -8
    assert "nothing is heard" in heard(folder, quiet).warnings[0]


def test_sharp_s_sounds_are_taken_back_and_vowels_are_not():
    vowel = hum(1.0)
    noise = dsp.band(np.random.default_rng(1).standard_normal(RATE // 4), 5000, 9000)
    speech = np.concatenate([vowel, dsp.edges(noise * 0.25 / np.abs(noise).max(), 0.02, 0.02), vowel])
    calmed = mixer.deess(speech)
    s_sound, first = slice(RATE + 3000, RATE + 9000), slice(0, RATE - 3000)
    assert dsp.levels(calmed[s_sound], 100).max() < dsp.levels(speech[s_sound], 100).max() - 3
    assert np.abs(calmed[first] - speech[first]).max() < 0.02 * np.abs(speech[first]).max()


def test_records_of_a_mix_are_written_whole(film):
    folder, timeline = film
    (folder / "timeline.json").write_text(timeline.model_dump_json())
    assert mixer.main([str(folder)]) == 0
    record = Mix.model_validate_json((folder / "mix.json").read_bytes())
    assert all(hashlib.sha256((folder / n).read_bytes()).hexdigest() == sha for n, sha in record.files.items())
    assert record.lufs == pytest.approx(mixer.TARGET_LUFS, abs=0.2)
    assert record.true_peak_dbtp <= mixer.CEILING_DB + 0.05
    assert not any(p.name.endswith(".part") for p in folder.iterdir())
    assert all(a <= b for a, b in itertools.pairwise(sorted(record.files)))
