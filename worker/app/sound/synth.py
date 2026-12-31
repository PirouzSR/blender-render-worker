"""Instruments made of sines and noise. Every function gives one note with a level near 1, ready to be placed."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

import numpy as np

from . import dsp
from .dsp import Sound
from .records import RATE

TOP_HZ = 9000.0  # no overtones above, they would only hiss


def hertz(note: float) -> float:
    """Of a key on the piano, 69 is A4."""
    return 440.0 * 2 ** ((note - 69) / 12)


def _time(seconds: float) -> Sound:
    return np.arange(max(round(seconds * RATE), 1)) / RATE


def _release(y: Sound, attack: float, release: float) -> Sound:
    return dsp.edges(y, attack, min(release, len(y) / RATE / 2))


# --- with a pitch -------------------------------------------------------------------------------


def epiano(note: float, seconds: float) -> Sound:
    """Two sines that bend each other: the electric piano of the seventies, played softly."""
    hz, t = hertz(note), _time(seconds + 0.25)
    bark = 1.1 * np.exp(-t / 0.22) + 0.25
    y = np.sin(2 * np.pi * hz * t + bark * np.sin(2 * np.pi * hz * t))
    y += 0.10 * np.exp(-t / 0.05) * np.sin(2 * np.pi * hz * 7 * t) * (hz * 7 < TOP_HZ)
    wobble = 1 - 0.06 * (1 - np.cos(2 * np.pi * 4.6 * t))
    return _release(0.8 * y * np.exp(-t / 1.1) * wobble, 0.004, 0.22)


def pluck(note: float, seconds: float) -> Sound:
    """A muted string: the high overtones are gone first."""
    hz, t = hertz(note), _time(max(seconds, 0.35) + 0.1)
    y = np.zeros_like(t)
    for k in range(1, 15):
        if k * hz > TOP_HZ:
            break
        y += (
            np.sin(2 * np.pi * k * hz * t * (1 + 0.00012 * k * k))
            * np.sin(np.pi * k * 0.23)
            / k
            * np.exp(-t * (2.6 + 2.1 * k))
        )
    return _release(1.1 * y, 0.003, 0.08)


def mallet(note: float, seconds: float) -> Sound:
    """A wooden bar over a tube, struck with felt."""
    hz, t = hertz(note), _time(max(seconds, 0.45))
    y = np.sin(2 * np.pi * hz * t) * np.exp(-t / 0.28)
    y += 0.28 * np.sin(2 * np.pi * 3.93 * hz * t) * np.exp(-t / 0.06) * (3.93 * hz < TOP_HZ)
    y += 0.10 * np.sin(2 * np.pi * 9.2 * hz * t) * np.exp(-t / 0.02) * (9.2 * hz < TOP_HZ)
    return _release(y, 0.003, 0.10)


def bell(note: float, seconds: float) -> Sound:
    """A small glass bell, far away."""
    hz, t = hertz(note), _time(seconds + 1.1)
    y = np.zeros_like(t)
    for ratio, weight, ring in ((1, 1.0, 0.9), (2.0, 0.35, 0.7), (2.76, 0.22, 0.45), (5.40, 0.10, 0.18)):
        if ratio * hz < TOP_HZ:
            y += weight * np.sin(2 * np.pi * ratio * hz * t) * np.exp(-t / ring)
    return _release(0.8 * y, 0.006, 0.4)


def pad(note: float, seconds: float) -> Sound:
    """Three slow voices a little out of tune, without sharp overtones."""
    hz, t = hertz(note), _time(seconds + 0.5)
    y = np.zeros_like(t)
    for cents, begin in ((-7, 0.1), (0, 0.45), (6, 0.8)):
        own = hz * 2 ** (cents / 1200)
        for k in range(1, 9):
            y += np.sin(2 * np.pi * (k * own * t + begin * k)) / k / np.sqrt(1 + (k * own / 650) ** 4)
    return _release(0.45 * y, min(0.35, seconds / 3), 0.5)


def bass(note: float, seconds: float) -> Sound:
    """Its overtones between 200 and 500 Hz are what a phone plays of it."""
    hz, t = hertz(note), _time(seconds + 0.06)
    y = sum(
        w * np.sin(2 * np.pi * k * hz * t) * np.exp(-t * d)
        for k, w, d in ((1, 1.0, 1.2), (2, 0.55, 2.2), (3, 0.35, 3.0), (4, 0.18, 4.5), (5, 0.08, 6.0))
    )
    return _release(0.8 * y, 0.006, 0.06)


# --- without a pitch ----------------------------------------------------------------------------


def _noise(seconds: float, low: float, high: float, seed: int) -> Sound:
    y = dsp.band(np.random.default_rng(seed).standard_normal(round(seconds * RATE)), low, high)
    return y / np.abs(y).max()


def kick(_note: float, _seconds: float) -> Sound:
    t = _time(0.28)
    sweep = 2 * np.pi * np.cumsum(52 + 120 * np.exp(-t / 0.028)) / RATE
    y = np.sin(sweep) * np.exp(-t / 0.10) + 0.35 * np.sin(3 * sweep) * np.exp(-t / 0.035)
    return _release(y + 0.12 * _noise(0.28, 300, 2500, 11) * np.exp(-t / 0.006), 0.002, 0.08)


def hat(_note: float, _seconds: float) -> Sound:
    t = _time(0.07)
    return _release(_noise(0.07, 6500, 12_000, 12) * np.exp(-t / 0.018), 0.001, 0.02)


def shaker(_note: float, _seconds: float) -> Sound:
    t = _time(0.11)
    return _release(_noise(0.11, 4500, 9500, 13) * np.exp(-(((t - 0.035) / 0.028) ** 2)), 0.010, 0.03)


def rim(_note: float, _seconds: float) -> Sound:
    t = _time(0.09)
    y = np.sin(2 * np.pi * 820 * t) * np.exp(-t / 0.014) + 0.5 * np.sin(2 * np.pi * 1730 * t) * np.exp(-t / 0.008)
    return _release(0.7 * y + 0.3 * _noise(0.09, 1500, 5000, 14) * np.exp(-t / 0.010), 0.001, 0.03)


def clap(_note: float, _seconds: float) -> Sound:
    """Several hands, never at the same moment."""
    t = _time(0.20)
    shape = sum(np.where(t >= d, np.exp(-(t - d) / 0.007), 0.0) for d in (0.0, 0.011, 0.021))
    shape = shape + 0.7 * np.where(t >= 0.028, np.exp(-(t - 0.028) / 0.050), 0.0)
    return _release(0.7 * _noise(0.20, 900, 3600, 15) * shape, 0.001, 0.05)


def cymbal(_note: float, _seconds: float) -> Sound:
    t = _time(1.9)
    return _release(0.6 * _noise(1.9, 3500, 11_000, 16) * (np.exp(-t / 0.55) + 0.4 * np.exp(-t / 0.05)), 0.004, 0.6)


def riser(_note: float, seconds: float) -> Sound:
    """Air that gets faster and brighter, up to the moment that matters."""
    t = _time(seconds)
    x = t / seconds
    low, high = (_noise(seconds, *edges, 17) for edges in ((400, 1200), (2500, 8000)))
    return _release((low * (1 - x) + high * x) * x**2.2, 0.05, 0.04)


INSTRUMENTS: dict[str, Callable[[float, float], Sound]] = {
    f.__name__: f
    for f in (epiano, pluck, mallet, bell, pad, bass, kick, hat, shaker, rim, clap, cymbal, riser)
}  # fmt: skip


@lru_cache(maxsize=512)
def note(instrument: str, key: float, seconds: float) -> Sound:
    return INSTRUMENTS[instrument](key, seconds)
