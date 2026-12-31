"""Composes the music of a film. Every film gets a piece of its own from its number, so nobody else has a right to it and
no two films sound the same.

A mood is a small style: tempo, scale, chords and patterns for its instruments. The number picks from these, draws a new
tune and shifts key, tempo and order. The bars are laid so that the lift of the film falls on the first beat of a bar.

A later version may take a track from a library here instead. It would have to give the same as `compose`: a stereo sound of
the length of the film and a description, and THIRD_PARTY_NOTICES.md would have to name its licence.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np

from ..models import MOODS
from . import dsp
from .dsp import Sound
from .records import RATE
from .synth import note as play_note

_KEYS = "C C# D Eb E F F# G Ab A Bb B".split()
_SCALES = {
    "major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10), "dorian": (0, 2, 3, 5, 7, 9, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
}  # fmt: skip
_TEMPO_ROOM = 0.06  # so much slower or faster a mood may be played to meet the lift
_BUS = {  # level of each instrument in the mix, in decibels
    "epiano": -13, "pluck": -10, "mallet": -11, "bell": -17, "pad": -20, "bass": -12, "kick": -8, "hat": -19,
    "shaker": -20, "rim": -13, "clap": -14, "cymbal": -20, "riser": -20,
}  # fmt: skip
_LEVEL_LUFS = -20.0  # of the finished piece; the mix sets the level in the film
_BEFORE_LIFT_DB = -3.0


@dataclass(frozen=True)
class Mood:
    """Patterns are bars of sixteen steps: a digit is a stroke and its strength, a dot is none."""

    bpm: float
    scale: str
    chords: tuple[tuple[int, ...], ...]  # steps of the scale from 0, four bars each
    comp: tuple[str, str]  # instrument and pattern of the chords
    figure: tuple[str, tuple[str, ...]]  # instrument and patterns of the running figure
    tune: str  # instrument of the melody
    low: str  # pattern of the bass
    drums: dict[str, str]
    fill: str = ""  # instrument that holds the chords in the background
    notes: int = 3  # in a chord; 4 adds the seventh
    swing: float = 0.0  # share of a sixteenth by which every second one comes late
    figure_high: int = 0  # octaves above the chords
    rich: dict[str, str] = field(default_factory=dict)  # further drums after the lift


_MOODS: dict[str, Mood] = {
    # Relaxed and warm, a desk lamp in the evening.
    "notebook": Mood(
        bpm=90, scale="dorian", chords=((0, 3, 6, 2), (0, 6, 3, 4), (3, 0, 4, 0)), comp=("epiano", "8.....5...6....."),
        figure=("pluck", ("....5...5.....5.", "..5.....5..5....", "......5...5.5...")), tune="mallet",
        low="8.....5...7...4.", drums={"kick": "9......4..8.....", "rim": "....7.......7...", "hat": "5.3.5.3.5.3.5.34"},
        notes=4, swing=0.28, rich={"shaker": "..4...4...4...4."},
    ),
    # Straight ahead, something is being built.
    "pulse": Mood(
        bpm=112, scale="minor", chords=((0, 5, 2, 6), (0, 3, 5, 6), (0, 2, 5, 3)), comp=("epiano", "7.....6.....5..."),
        figure=("pluck", ("7.5.6.5.7.5.6.5.", "7..5..6.7..5..6.", "7.55.6.57.55.6.5")), tune="bell",
        low="7.7.7.7.7.7.7.7.", drums={"kick": "8...8...8...8...", "hat": "..6...6...6...6."}, fill="pad",
        rich={"clap": "....7.......7...", "shaker": "3.4.3.4.3.4.3.4."},
    ),
    # Clear and curious, light on water.
    "glass": Mood(
        bpm=100, scale="lydian", chords=((0, 1, 5, 4), (0, 4, 1, 5), (5, 4, 0, 1)), comp=("bell", "6..............."),
        figure=("mallet", ("6...5.5...5.5...", "6..5..5.6..5..5.", "6.5...5.6.5...5.")), tune="bell",
        low="8.......5.......", drums={"kick": "8.........6.....", "rim": "....5.......5..3", "shaker": "4.3.4.3.4.3.4.3."},
        fill="pad", figure_high=1, rich={"hat": "..5...5...5...5."},
    ),
    # Busy and exact, many small wheels.
    "clockwork": Mood(
        bpm=120, scale="dorian", chords=((0, 0, 3, 4), (0, 6, 3, 0), (0, 2, 3, 6)), comp=("pluck", "7.......6......."),
        figure=("mallet", ("7..6..6.7..6..6.", "7..6.6..7..6.6..", "7.6..6.67.6..6.6")), tune="epiano",
        low="8.....6.8.......", drums={"kick": "9.....6...8.....", "rim": "5..4..4.5..4..4.", "hat": "3.5.3.5.3.5.3.5."},
        rich={"clap": "....6.......6..."},
    ),
    # Slow and wide, a city at night from above.
    "dusk": Mood(
        bpm=82, scale="minor", chords=((0, 5, 2, 6), (0, 3, 5, 4), (5, 6, 0, 0)), comp=("epiano", "7.........5....."),
        figure=("bell", ("5.....5.....5...", "..5.....5.....5.", "5...5.....5.....")), tune="epiano",
        low="8.........6.....", drums={"kick": "9.........7.....", "clap": "........7.......", "hat": "4.4.4.4.4.444.4."},
        fill="pad", notes=4, figure_high=1, rich={"shaker": "..4...4...4...4.", "rim": "......4.......4."},
    ),
    # Bright and friendly, the morning of a trip.
    "sunrise": Mood(
        bpm=106, scale="major", chords=((0, 4, 5, 3), (0, 3, 5, 4), (3, 4, 0, 5)), comp=("epiano", "7..6..6...6.5..."),
        figure=("mallet", ("6.5.6...6.5.6...", "6..5..6...5.6...", "6.5.5.6.5.5.6.5.")), tune="pluck",
        low="8..5..7...6.....", drums={"kick": "8...6...8...6...", "hat": "3.5.3.5.3.5.3.5.", "rim": "....5.......5..."},
        figure_high=1, rich={"clap": "....7.......7...", "shaker": "4343434343434343"},
    ),
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Piece:
    sound: Sound
    mood: str
    key: str
    bpm: float


def seed_for(job_id: str) -> int:
    return int.from_bytes(hashlib.sha256(f"music:{job_id}".encode()).digest()[:6])


def mood_for(seed: int) -> str:
    return MOODS[seed % len(MOODS)]


def _tempo(wanted: float, lift: float) -> tuple[float, int]:
    """Tempo and number of whole bars before the lift."""
    bars = max(round(lift * wanted / 240), 1)
    bpm = 240 * bars / lift
    if abs(bpm / wanted - 1) > _TEMPO_ROOM:  # a lift after a few seconds: keep the tempo, count in beats
        beats = max(round(lift * wanted / 60), 1)
        bpm = 60 * beats / lift
        if abs(bpm / wanted - 1) > 2 * _TEMPO_ROOM:
            return wanted, 0
        return bpm, beats // 4
    return bpm, bars


def compose(seconds: float, lift: float, seed: int, mood: str) -> Piece:
    style, rng = _MOODS[mood], np.random.default_rng(seed)
    bpm, _ = _tempo(style.bpm * rng.uniform(0.97, 1.03), lift)
    beat = 60 / bpm
    bar = 4 * beat
    first = lift - np.ceil(lift / bar - 1e-6) * bar  # an unfinished bar may come before the first picture
    root = 48 + int(rng.integers(-5, 7))  # C3, from G2 to F#3
    scale = _SCALES[style.scale]
    order = style.chords[rng.integers(len(style.chords))]
    figures = [style.figure[1][i] for i in rng.permutation(len(style.figure[1]))[:2]]  # before and after the lift
    close = max(seconds - max(1.7, 2 * beat), 0.0)  # the last chord has this long to fade
    ending = first + np.floor((close - first) / beat + 1e-6) * beat  # on a beat
    score = _Score(round(seconds * RATE), beat, style.swing, rng)

    def pitch(step: int, octave: int = 0) -> int:
        return root + scale[step % 7] + 12 * (step // 7 + octave)

    voicing: list[int] = []
    motif = _motif(rng)
    count = int(np.ceil((ending - first) / bar))
    lift_bar = round((lift - first) / bar)
    for number in range(count):
        begin = first + number * bar
        stage = 0 if number < min(1, lift_bar) else 1 if number < lift_bar else 2
        degree = order[(number - lift_bar) % 4]
        voicing = _voice([pitch(degree + 2 * i) for i in range(style.notes)], voicing)
        until = min(begin + bar, ending)
        thin = stage == 1 and number % 8 == 6 and number < lift_bar - 1  # a bar to breathe
        play = score.within(begin, until)

        play(style.comp[0], style.comp[1], [voicing], length=6, pan=-0.15)
        if begin < 0:  # the film starts inside of this bar
            play.one(style.comp[0], voicing, -begin, until, 0.7, -0.15)
        if style.fill:
            play.one(style.fill, voicing, 0.0, bar, 0.8, 0.0)
        ladder = [*voicing, *(n + 12 for n in voicing)]
        run = [[ladder[(i * 2 + number) % len(ladder)] + 12 * style.figure_high] for i in range(16)]
        play(style.figure[0], figures[stage == 2], run, length=2, pan=0.35)
        if stage:
            ground, fifth = [pitch(degree, -1)], [pitch(degree + 4, -1)]
            play("bass", style.low, [ground, ground, ground, fifth, ground], length=3, pan=0.0)
        for drum, pattern in (style.drums | (style.rich if stage == 2 else {})).items():
            if drum == "kick" and (thin or (number == lift_bar - 1 and lift_bar > 1)):
                pattern = pattern[:8] + "." * 8  # a small hole makes the lift larger
            if stage == 0 and drum in ("clap", "rim"):
                continue
            play(drum, pattern, [[60]], length=1, pan={"hat": 0.25, "shaker": -0.3}.get(drum, 0.0))
        if stage == 2 or (stage == 1 and number % 4 in (2, 3)):
            for step, length, move, strength in motif[number % 2]:
                key = pitch(degree + move, 1 if stage == 2 else 0)
                play.one(
                    style.tune, [key], step * beat / 4, length * beat / 4, strength * (1.0 if stage == 2 else 0.7), -0.3
                )

    if first < -0.01:
        score.put("kick", 60, 0.0, 0.3, 0.8, 0.0)  # there is a beat from the first picture on
    if lift > 1.5 * bar and lift < ending:
        score.put("riser", 60, lift - min(bar, 2.2), min(bar, 2.2), 1.0, 0.0)
        score.put("cymbal", 60, lift, 1.9, 0.9, 0.1)
    last = _voice([pitch(2 * i) for i in range(style.notes)], voicing)
    for i, key in enumerate(last):
        score.put("epiano", key, ending + 0.02 * i, seconds - ending, 0.9, 0.0)
        score.put("bell", key + 12, ending + 0.07 * i, 1.2, 0.8, -0.2 + 0.2 * i)
    score.put("bass", pitch(0, -1), ending, seconds - ending, 0.9, 0.0)
    score.put("kick", 60, ending, 0.3, 0.9, 0.0)
    sound = score.mixed()
    t = np.arange(len(sound)) / RATE
    sound *= dsp.gain(_BEFORE_LIFT_DB) ** (1 - dsp.ramp(t, lift - 0.6 * bar, 0.6 * bar))[:, None]
    return Piece(_finish(sound, seconds), mood, f"{_KEYS[root % 12]} {style.scale}", round(bpm, 1))


def _motif(rng: np.random.Generator) -> list[list[tuple[int, int, int, float]]]:
    """Two bars of melody: step, length, steps of the scale above the chord, strength. The second bar answers."""
    rhythm = [(0, 3), (3, 3), (6, 2), (8, 4), (12, 4)]
    chosen = sorted(rng.choice(len(rhythm), 3, replace=False))
    walk = [int(w) for w in rng.choice([0, 2, 4, 7], 3)]
    call = [(*rhythm[i], walk[k], 0.9 - 0.1 * k) for k, i in enumerate(chosen)]
    answer = [(*rhythm[i], walk[k] + int(rng.choice([-2, 0, 2])), 0.8 - 0.1 * k) for k, i in enumerate(chosen[:2])]
    return [call, answer]


def _voice(keys: list[int], before: list[int]) -> list[int]:
    """The turn of a chord that lies closest to the one before, between F3 and E5."""
    options = []
    for turn in range(len(keys)):
        chord = sorted(k + 12 if i < turn else k for i, k in enumerate(keys))
        for octave in (-12, 0, 12):
            options.append([k + octave for k in chord])
    fitting = [c for c in options if c[0] >= 53 and c[-1] <= 76] or options
    target = before or [60, 64, 67, 71][: len(keys)]
    return min(fitting, key=lambda c: sum(abs(a - b) for a, b in zip(c, target, strict=True)))


class _Score:
    def __init__(self, count: int, beat: float, swing: float, rng: np.random.Generator) -> None:
        self._buses = {name: np.zeros((count, 2)) for name in _BUS}
        self._step, self._swing, self._rng = beat / 4, swing, rng

    def put(self, instrument: str, key: float, at: float, seconds: float, strength: float, pan: float) -> None:
        """`pan` from -1, left, to 1. Only the level differs between the sides, so nothing is lost on one speaker."""
        clip = play_note(instrument, key, round(seconds, 3))
        turn = (pan + 1) * np.pi / 4
        sides = np.array([np.cos(turn), np.sin(turn)]) * np.sqrt(2)
        dsp.add(self._buses[instrument], clip[:, None] * sides * strength, at)

    def within(self, begin: float, end: float) -> _Bar:
        return _Bar(self, begin, end)

    def mixed(self) -> Sound:
        return sum(bus * dsp.gain(_BUS[name]) for name, bus in self._buses.items())


class _Bar:
    def __init__(self, score: _Score, begin: float, end: float) -> None:
        self._score, self._begin, self._end = score, begin, end

    def one(self, instrument: str, keys: list[int], at: float, seconds: float, strength: float, pan: float) -> None:
        if self._begin + at < self._end - 0.02 and self._begin + at > -0.02:
            for key in keys:
                self._score.put(
                    instrument, key, self._begin + at, min(seconds, self._end - self._begin - at), strength, pan
                )

    def __call__(self, instrument: str, pattern: str, keys: list[list[int]], *, length: int, pan: float) -> None:
        """One stroke after the other takes the next of `keys`, over and over."""
        score = self._score
        strokes = [(i, int(c)) for i, c in enumerate(pattern) if c != "."]
        for order, (step, strength) in enumerate(strokes):
            late = score._swing * (step % 2) + (score._swing * 0.5 if step % 4 == 2 else 0)
            loose = score._rng.normal(0, 0.004) if instrument not in ("kick", "bass") else 0.0
            at = (step + late) * score._step + loose
            force = (strength / 9) ** 1.5 * score._rng.uniform(0.88, 1.0)
            self.one(
                instrument, keys[order % len(keys)], max(at, 0.0) if step == 0 else at, length * score._step, force, pan
            )


def _finish(x: Sound, seconds: float) -> Sound:
    """Room for the voice between 1 and 4 kHz, no rumble that a phone cannot play, and a clean end."""
    room = dsp.bell(-7.0, 2000, 0.8)
    x = dsp.shape(x, lambda f: room(f) / np.sqrt(1 + (90 / np.maximum(f, 1e-3)) ** 4))
    t = np.arange(len(x)) / RATE
    x *= (1 - dsp.ramp(t, seconds - 0.7, 0.65))[:, None]
    # A phone wants an even bed: peaks of the drums are taken back a little.
    x *= dsp.gain(_LEVEL_LUFS - dsp.loudness(x))
    mono = np.abs(x).max(axis=1)
    want = np.minimum(1.0, dsp.gain(-9.0) / np.maximum(mono, 1e-9))
    reach = round(0.003 * RATE)
    return x * dsp.smooth(dsp.lowest(want, reach), 2 * (reach // 2) + 1)[:, None]
