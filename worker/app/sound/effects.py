"""Small sounds in the character of pencil and paper, calculated from noise and damped tones. No recording is used."""

from __future__ import annotations

from collections.abc import Sequence
from functools import cache

import numpy as np

from . import dsp
from .dsp import Sound
from .records import RATE, Event

# Loudest 400 ms in LUFS next to a voice at -14, and the highest a sample may be: short sounds have high peaks.
# The stroke opens the film and has to be noticed.
LEVELS = {"stroke": -20.0, "hit": -26.0, "page": -28.0, "tick": -30.0, "marker": -29.0}
TOP_DB = {"stroke": -7.0}
_TOP_DB = -15.0
ALONE_LOUDER_DB = 6.0


def _finish(y: Sound, attack: float, release: float) -> Sound:
    y = dsp.edges(y, attack, release)
    return y / np.abs(y).max()


def _tooth(rng: np.random.Generator, n: int, per_second: float, hold_ms: float) -> Sound:
    """The surface of the paper: many small, uneven bumps."""
    bumps = np.where(rng.random(n) < per_second / RATE, rng.uniform(0.3, 1.0, n), 0.0)
    hold = round(hold_ms / 1000 * RATE)
    return np.convolve(bumps, np.exp(-np.arange(4 * hold) / hold))[:n]


def _stroke(rng: np.random.Generator) -> Sound:
    """A pencil draws a line: fast at first, then slower."""
    n = round(rng.uniform(0.60, 0.70) * RATE)
    speed = np.sin(np.pi * np.linspace(0, 1, n) ** 0.5) ** 0.7
    y = dsp.band(rng.standard_normal(n), 1400, 7000) * (0.35 + _tooth(rng, n, 420, 1.2)) * speed
    y += 0.25 * dsp.band(rng.standard_normal(n), 250, 700) * speed  # the table under the sheet
    return _finish(y, 0.020, 0.080)


def _marker(rng: np.random.Generator) -> Sound:
    """A soft felt pen, wider and duller than the pencil."""
    n = round(0.45 * RATE)
    speed = np.sin(np.pi * np.linspace(0, 1, n)) ** 0.6
    y = dsp.band(rng.standard_normal(n), 500, 2600) * (0.6 + 0.6 * _tooth(rng, n, 160, 3.0)) * speed
    return _finish(y, 0.040, 0.090)


def _tick(rng: np.random.Generator) -> Sound:
    """The tip of the pencil touches the paper."""
    n = round(0.110 * RATE)
    t, tune = np.arange(n) / RATE, rng.uniform(0.94, 1.06)
    parts = ((420, 1.0, 0.018), (1150, 0.6, 0.012), (2300, 0.3, 0.008))
    y = sum(a * np.sin(2 * np.pi * f * tune * t) * np.exp(-t / d) for f, a, d in parts)
    y += 0.8 * dsp.band(rng.standard_normal(n), 900, 5000) * np.exp(-t / 0.009)
    return _finish(y, 0.004, 0.040)


def _page(rng: np.random.Generator) -> Sound:
    """A sheet turns: air first, then the paper settles."""
    n = round(0.60 * RATE)
    x, noise = np.linspace(0, 1, n), rng.standard_normal(n)
    air = dsp.band(noise, 500, 1800) * np.exp(-(((x - 0.38) / 0.20) ** 2))
    edge = dsp.band(noise, 1800, 6500) * np.exp(-(((x - 0.62) / 0.13) ** 2)) * (0.3 + _tooth(rng, n, 130, 2.5))
    return _finish(air + 1.1 * edge, 0.060, 0.100)


def _hit(rng: np.random.Generator) -> Sound:
    """Something small and soft lands on the pad. The parts at 300 to 500 Hz are for the phone."""
    n = round(0.320 * RATE)
    t = np.arange(n) / RATE
    sweep = 2 * np.pi * np.cumsum(120 + 60 * np.exp(-t / 0.03)) / RATE
    y = np.sin(sweep) * np.exp(-t / 0.070) + 0.55 * np.sin(2.6 * sweep) * np.exp(-t / 0.040)
    y += 0.5 * dsp.band(rng.standard_normal(n), 300, 1500) * np.exp(-t / 0.020)
    return _finish(y, 0.004, 0.080)


_MADE_BY = {"stroke": _stroke, "marker": _marker, "tick": _tick, "page": _page, "hit": _hit}


@cache
def effect(kind: str, variant: int = 0) -> Sound:
    """Each repetition is a little different, as by hand."""
    return _MADE_BY[kind](np.random.default_rng([sum(kind.encode()), variant]))


def track(events: Sequence[Event], count: int, louder_db: float = 0.0) -> Sound:
    out, seen = np.zeros(count), dict.fromkeys(LEVELS, 0)
    for event in events:
        clip = effect(event.kind, seen[event.kind])
        seen[event.kind] += 1
        level = min(LEVELS[event.kind] - dsp.momentary(clip), TOP_DB.get(event.kind, _TOP_DB)) + louder_db
        dsp.add(out, clip * dsp.gain(level), event.at)
    return out
