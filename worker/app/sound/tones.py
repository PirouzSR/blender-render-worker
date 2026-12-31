"""The waves of a scene about sound, for the ear: calculated from the same phase and heights as the picture.

    y(t) = a sin(wt) + g(t) b sin(wt + p(t))

p is the phase that the dial shows and g the share of wave B that is drawn. The level is one number for the whole scene, so
what gets louder or softer does so because of the sum and nothing else.
"""

from __future__ import annotations

import numpy as np

from . import dsp
from .dsp import Sound
from .records import RATE, SceneTimes, Tone

# A phone plays next to nothing below 300 Hz. A low tone becomes a hum with overtones up to HUM_TOP_HZ, and every part is
# late by the same time. Only odd overtones, because half a wave of the tone has to be half a wave of each of them:
# otherwise a copy that is turned upside down would not be the same as one that is late by half a wave.
HUM_BELOW_HZ, HUM_TOP_HZ = 300.0, 800.0
# Loudest moment of a scene in LUFS, next to a voice at -14. High tones are unpleasant long before they are loud.
_COMFORT = ((300, -22), (1000, -26), (3000, -28), (5000, -30), (10_000, -32), (16_000, -34))
ALONE_LOUDER_DB = 6.0  # in a film without a voice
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


def comfortable(hz: float) -> float:
    return float(np.interp(np.log(hz), np.log([f for f, _ in _COMFORT]), [level for _, level in _COMFORT]))


def _raw(tone: Tone, t: Sound, share: Sound, shift: Sound) -> Sound:
    y = np.zeros_like(t)
    for k, weight in partials(tone.hz).items():
        turn = 2 * np.pi * k * tone.hz * t
        y += weight * (tone.a * np.sin(turn) + tone.b * share * np.sin(turn + k * shift))
    return y


def sound(times: SceneTimes, louder_db: float = 0.0) -> Sound:
    """The whole scene from its first picture to its last."""
    tone = times.tone
    t = np.arange(round(times.seconds * RATE)) / RATE
    y = _raw(tone, t, share_of_b(times, t), phase(times, t))
    # The loudest moment, as a steady tone of one second.
    weights = partials(tone.hz)
    rough = sum((weight * height(times, t[::480], k)) ** 2 for k, weight in weights.items())
    top = t[::480][int(np.argmax(rough))]
    still = np.arange(RATE) / RATE
    at = np.full_like(still, top)
    loudest = dsp.momentary(_raw(tone, still, share_of_b(times, at), phase(times, at)))
    y *= dsp.gain(comfortable(tone.hz) + louder_db - loudest)
    return dsp.edges(y, ATTACK, RELEASE)


def measured(x: Sound, hz: float) -> float:
    """Height of the tone `hz` in a piece of sound."""
    turn = 2 * np.pi * hz * np.arange(len(x)) / RATE
    window = np.hanning(len(x))
    return float(2 * np.abs(np.sum(x * window * np.exp(-1j * turn))) / window.sum())
