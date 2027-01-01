"""Listens to the finished file and says what a viewer with a phone would complain about."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import groupby

import numpy as np

from . import dsp, tones
from .dsp import Sound
from .records import RATE, Mix, SceneTimes, Timeline

LOUDNESS_ROOM = 1.0
MAX_TRUE_PEAK_DB = -1.5
MAX_SILENCE_S = 2.5
SILENT_DB = -55.0  # a quarter of the way down to the noise of a quiet room, for a film at -14 LUFS
MAX_LAG_S = 0.02  # of the voice behind its caption; people notice from about 0.04
TONE_ROOM = 0.10  # of the height of wave A
TONE_WINDOW_S = 0.25  # so much of a steady tone it takes to measure it
# The voice over everything else, on a small loudspeaker. A single tone hides much less of it than music does.
CLEAR_DB, CLEAR_OF_TONE_DB = 8.0, 4.0


@dataclass(slots=True)
class Heard:
    """Name, passed, expected, actual, in the way of qc.Checks."""

    checks: list[tuple[str, bool, str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add(self, name: str, passed: bool, expected: str, actual: str) -> None:
        self.checks.append((name, bool(passed), expected, actual))


def phone(x: Sound) -> Sound:
    """Roughly what the small loudspeaker of a phone makes of a sound: nothing low, a hill at 3 kHz, little above 14 kHz."""
    hill = dsp.bell(4.0, 3000, 0.8)
    return dsp.shape(
        x, lambda f: hill(f) / np.sqrt((1 + (450 / np.maximum(f, 1e-3)) ** 6) * (1 + (f / 14_000) ** 8))
    )  # fmt: skip


def listen(timeline: Timeline, mix: Mix, film: Sound, voice: Sound, lufs: float, true_peak: float) -> Heard:
    """`film` is the decoded sound of the file, `voice` what the mixer put into it as the voice."""
    heard = Heard()
    if mix.target_lufs is not None:
        low, high = mix.target_lufs - LOUDNESS_ROOM, mix.target_lufs + LOUDNESS_ROOM
        heard.add("loudness", low <= lufs <= high, f"{low:g} to {high:g} LUFS", f"{lufs:.1f} LUFS")
    heard.add("true_peak", true_peak <= MAX_TRUE_PEAK_DB, f"<= {MAX_TRUE_PEAK_DB:g} dBTP", f"{true_peak:.1f} dBTP")
    clipped = int(np.count_nonzero(np.abs(film) >= 0.999))
    heard.add("no_clipping", clipped == 0, "0 samples at full scale", f"{clipped}")
    mono = film.mean(axis=1)
    count = min(len(mono), len(voice))
    mono, voice = mono[:count], voice[:count]
    _speech(heard, timeline, mono, voice)
    _silence(heard, timeline, mono)
    for scene in timeline.scenes:
        if scene.tone:
            _tone(heard, scene, mono - voice)
    return heard


def _piece(x: Sound, begin: float, end: float) -> Sound:
    return x[max(round(begin * RATE), 0) : round(end * RATE)]


def _speech(heard: Heard, timeline: Timeline, mono: Sound, voice: Sound) -> None:
    spoken = [scene for scene in timeline.scenes if scene.sentences]
    if not spoken:
        return
    found, small_film, small_voice, unclear = [], phone(mono), phone(voice), []
    for scene in spoken:
        whole = True
        for sentence in scene.sentences:
            a, b = (_piece(x, sentence.start, sentence.end) for x in (mono, voice))
            power = float(np.dot(b, b))
            share = float(np.dot(a, b)) / power if power > 0 else 0.0
            whole &= 0.7 < share < 1.3 and dsp.momentary(b) > -30
        if whole:
            found.append(scene.scene)
        a, b = (_piece(x, scene.sentences[0].start, scene.sentences[-1].end) for x in (small_film, small_voice))
        over = dsp.loudness(b) - dsp.loudness(a - b)
        if over < (CLEAR_OF_TONE_DB if scene.tone else CLEAR_DB):
            unclear.append(f"{scene.scene} ({over:.0f} dB)")
    wanted = [scene.scene for scene in spoken]
    heard.add("speech_in_scenes", found == wanted, _list(wanted), _list(found))
    lag = _lag(mono, voice, spoken[0].sentences[0].start)
    heard.add("speech_on_time", abs(lag) <= MAX_LAG_S, f"within {MAX_LAG_S * 1000:.0f} ms", f"{lag * 1000:+.1f} ms")
    if unclear:
        heard.warnings.append(f"on a phone the voice is hardly above the other sounds in scene {', '.join(unclear)}")


def _list(numbers: list[int]) -> str:
    return ", ".join(map(str, numbers)) or "none"


def _lag(mono: Sound, voice: Sound, start: float) -> float:
    """How much later the voice comes in the file than it should."""
    a, b = (_piece(x, start, start + 5) for x in (mono, voice))
    size = 2 * len(a)
    match = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)), size)
    at = int(np.argmax(match))
    return (at if at < size // 2 else at - size) / RATE


def _silence(heard: Heard, timeline: Timeline, mono: Sound) -> None:
    level = dsp.levels(mono, 100.0)
    quiet = level < SILENT_DB
    for scene in timeline.scenes:
        if scene.tone:  # two waves that cancel are meant to be silent
            quiet[int(scene.start * 10) : int(np.ceil((scene.start + scene.seconds) * 10))] = False
    longest, where, at = 0.0, 0.0, 0
    for silent, run in groupby(quiet):
        length = len(list(run))
        if silent and length / 10 > longest:
            longest, where = length / 10, at / 10
        at += length
    if timeline.music:
        heard.add("no_long_silence", longest <= MAX_SILENCE_S, f"<= {MAX_SILENCE_S:g} s", f"{longest:.1f} s")
    elif longest > MAX_SILENCE_S and any(scene.sentences for scene in timeline.scenes):  # the brief wanted no music
        heard.warnings.append(f"nothing is heard for {longest:.1f} s from {where:.1f} s on; music would fill it")


def _tone(heard: Heard, scene: SceneTimes, mono: Sound) -> None:
    """The ear must get the number that the picture shows: wave A alone, then the sum when nothing changes any more.

    `mono` is without the voice. What is left of it after the encoder still disturbs, so nobody may speak meanwhile.
    """
    start = (scene.glide or scene.join)[1] + 0.03
    before = _free(scene, tones.ATTACK + 0.05, scene.join[0])
    after = _free(scene, start, scene.seconds - tones.RELEASE - 0.05)
    if min(before[1] - before[0], after[1] - after[0]) < TONE_WINDOW_S:
        return
    alone, both = (
        tones.measured(_piece(mono, scene.start + a, scene.start + b), scene.tone.hz) for a, b in (before, after)
    )
    ratio = both / max(alone, 1e-9)
    expected = float(tones.height(scene, np.array([scene.seconds]))[0]) / scene.tone.a
    passed = abs(ratio - expected) <= TONE_ROOM
    heard.add(f"tone_scene_{scene.scene}", passed, f"{expected:.2f} +/- {TONE_ROOM:g} of wave A", f"{ratio:.2f}")


def _free(scene: SceneTimes, begin: float, end: float) -> tuple[float, float]:
    """The longest time between two moments of a scene in which nobody speaks, or all of it when that is too short."""
    gaps, at = [], begin
    for sentence in scene.sentences:
        gaps.append((at, min(sentence.start - scene.start - 0.03, end)))
        at = max(at, sentence.end - scene.start + 0.03)
    best = max([*gaps, (at, end)], key=lambda gap: gap[1] - gap[0])
    return best if best[1] - best[0] >= TONE_WINDOW_S else (begin, end)
