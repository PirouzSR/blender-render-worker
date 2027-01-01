"""The waves of a scene about sound, for the ear: calculated from the same phase and heights as the picture.

    y(t) = a sin(wt) + g(t) b sin(wt + p(t))

p is the phase that the dial shows and g the share of wave B that is drawn. One wave is about equally loud at every
frequency and in every scene of a film. So what is louder or softer, also from scene to scene, is so because of the sum
and nothing else.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from . import dsp
from .dsp import Sound
from .records import RATE, SceneTimes

# A phone plays next to nothing below 300 Hz. A low tone becomes a hum with overtones up to HUM_TOP_HZ, and every part is
# late by the same time. Only odd overtones, because half a wave of the tone has to be half a wave of each of them:
# otherwise a copy that is turned upside down would not be the same as one that is late by half a wave.
HUM_BELOW_HZ, HUM_TOP_HZ = 300.0, 800.0
# The highest wave of a film, alone, in LUFS next to a voice at -14. Two of them together are 6 dB louder. Very high tones
# are unpleasant before they are loud.
_ONE_WAVE = ((1000, -28.5), (5000, -30.5), (10_000, -32), (16_000, -34))
ALONE_LOUDER_DB = 3.0  # in a film without a voice
OPENING_LOUDER_DB = 9.0
ATTACK, RELEASE = 0.15, 0.20


def smooth(x: Sound) -> Sound:
    """As in scenes/lib/law.py."""
    x = np.clip(x, 0.0, 1.0)
    return x * x * x * (x * (6 * x - 15) + 10)


def _along(t: Sound, span: tuple[float, float] | None, *, without: float) -> Sound:
    return np.full_like(t, without) if span is None else smooth((t - span[0]) / (span[1] - span[0]))


def share_of_b(times: SceneTimes, t: Sound) -> Sound:
    return _along(t, times.join, without=1.0)


def phase(times: SceneTimes, t: Sound) -> Sound:
    """In radians."""
    tone = times.tone
    change = _along(t, times.glide, without=0.0)
    return np.radians(tone.phase_start_deg + (tone.phase_end_deg - tone.phase_start_deg) * change)


def height(times: SceneTimes, t: Sound, partial: int = 1) -> Sound:
    """Of the sum, in the unit of the brief: the number that the picture shows."""
    tone = times.tone
    return np.abs(tone.a + tone.b * share_of_b(times, t) * np.exp(1j * partial * phase(times, t)))


def partials(hz: float) -> dict[int, float]:
    if hz >= HUM_BELOW_HZ:
        return {1: 1.0}
    odd = range(3, max(int(HUM_TOP_HZ / hz), 3) + 1, 2)
    return {1: 1.0} | {k: 0.7 * min(1.0, (300 / (k * hz)) ** 2) for k in odd}


def level_of_one(hz: float) -> float:
    return float(np.interp(np.log(hz), np.log([f for f, _ in _ONE_WAVE]), [level for _, level in _ONE_WAVE]))


def highest(scenes: Iterable[SceneTimes]) -> float:
    """The highest single wave of the film, to which all others are compared."""
    return max((max(s.tone.a, s.tone.b) for s in scenes if s.tone), default=1.0)


def _sine(hz: float, t: Sound, shift: Sound | float = 0.0) -> Sound:
    return sum(w * np.sin(2 * np.pi * k * hz * t + k * shift) for k, w in partials(hz).items())


def _scale(hz: float) -> float:
    """Brings a wave of height 1 to its level, measured on a steady second of it."""
    return dsp.gain(level_of_one(hz) - dsp.momentary(_sine(hz, np.arange(RATE) / RATE)))


def sound(times: SceneTimes, highest: float, louder_db: float = 0.0) -> Sound:
    """The whole scene from its first picture to its last."""
    tone = times.tone
    t = np.arange(round(times.seconds * RATE)) / RATE
    y = tone.a * _sine(tone.hz, t) + tone.b * share_of_b(times, t) * _sine(tone.hz, t, phase(times, t))
    return dsp.edges(y * _scale(tone.hz) * dsp.gain(louder_db) / highest, ATTACK, RELEASE)


def opening(hz: float, seconds: float) -> Sound:
    """The sound that the film is about, which stops at once."""
    y = _sine(hz, np.arange(round(seconds * RATE)) / RATE)
    return dsp.edges(y * _scale(hz) * dsp.gain(OPENING_LOUDER_DB), 0.012, 0.010)


def measured(x: Sound, hz: float) -> float:
    """Height of the tone `hz` in a piece of sound."""
    turn = 2 * np.pi * hz * np.arange(len(x)) / RATE
    window = np.hanning(len(x))
    return float(2 * np.abs(np.sum(x * window * np.exp(-1j * turn))) / window.sum())
