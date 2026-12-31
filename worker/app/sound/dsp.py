"""Filters, meters and files for sound, with numpy alone.

A sound is an array of numbers between -1 and 1 at 48 kHz: one row for the same sound left and right, or the shape (n, 2).
Filters work on the whole sound at once in its spectrum. So they do not shift it in time, and a voice stays with its
caption.
"""

from __future__ import annotations

import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from .records import RATE

type Sound = NDArray[np.float64]
SILENCE_DB = -120.0
_PAD = RATE // 2  # so that the end of a sound does not ring into its start


def db(value: float) -> float:
    return 20 * float(np.log10(max(float(value), 1e-9)))


def gain(decibels: float) -> float:
    return 10 ** (decibels / 20)


def ramp(t: Sound, begin: float, length: float) -> Sound:
    """0 to 1 without a corner, so that nothing clicks."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip((t - begin) / length, 0.0, 1.0))


def edges(x: Sound, attack: float, release: float) -> Sound:
    t = np.arange(len(x)) / RATE
    return x * ramp(t, 0.0, attack) * (1 - ramp(t, len(x) / RATE - release, release))


def add(track: Sound, clip: Sound, at: float) -> None:
    """Puts `clip` into `track`, `at` seconds after its start. What is outside of the track is left out."""
    first = round(at * RATE)
    skip = max(-first, 0)
    count = min(len(clip) - skip, len(track) - first - skip)
    if count > 0:
        track[first + skip : first + skip + count] += clip[skip : skip + count]


# --- filters ------------------------------------------------------------------------------------


def _fast_length(n: int) -> int:
    """The next length with small factors only, which the transform likes."""
    best = 1 << (n - 1).bit_length()
    for odd in (3, 5, 9, 15):
        power = max((n - 1) // odd, 1).bit_length()
        best = min(best, odd << power) if odd << power >= n else best
    return best


def shape(x: Sound, response: Callable[[Sound], Sound]) -> Sound:
    """Multiplies the spectrum of `x` with `response(frequencies)`."""
    size = _fast_length(len(x) + _PAD)
    weights = response(np.fft.rfftfreq(size, 1 / RATE))
    spectrum = np.fft.rfft(x, size, axis=0)
    spectrum *= weights if x.ndim == 1 else weights[:, None]
    return np.fft.irfft(spectrum, size, axis=0)[: len(x)]


def highpass(x: Sound, hz: float, order: int = 2) -> Sound:
    return shape(x, lambda f: 1 / np.sqrt(1 + (hz / np.maximum(f, 1e-3)) ** (2 * order)))


def lowpass(x: Sound, hz: float, order: int = 2) -> Sound:
    return shape(x, lambda f: 1 / np.sqrt(1 + (f / hz) ** (2 * order)))


def band(x: Sound, low: float, high: float, order: int = 2) -> Sound:
    return shape(
        x,
        lambda f: 1 / np.sqrt((1 + (low / np.maximum(f, 1e-3)) ** (2 * order)) * (1 + (f / high) ** (2 * order))),
    )


def bell(decibels: float, hz: float, octaves: float) -> Callable[[Sound], Sound]:
    """A smooth hill (or valley) in the spectrum, `octaves` wide to each side."""
    return lambda f: 10 ** (decibels / 20 * np.exp(-0.5 * (np.log2(np.maximum(f, 1.0) / hz) / octaves) ** 2))


def double_rate(x: Sound) -> Sound:
    """24 kHz, as the voice model speaks, to 48 kHz."""
    size = _fast_length(len(x) + _PAD)
    spectrum = np.fft.rfft(x, size)
    return 2 * np.fft.irfft(np.concatenate([spectrum, np.zeros(size // 2, complex)]), 2 * size)[: 2 * len(x)]


# --- meters -------------------------------------------------------------------------------------


def levels(x: Sound, ms: float = 10.0) -> Sound:
    """The level in decibels of every piece of `ms` milliseconds."""
    size = round(ms / 1000 * RATE)
    pieces = x[: len(x) // size * size].reshape(-1, size)
    return 20 * np.log10(np.sqrt(np.mean(pieces**2, axis=1)) + 1e-9)


def _k_weight(f: Sound) -> Sound:
    """How ITU-R BS.1770 weighs a frequency: its two filters for 48 kHz."""
    z = np.exp(-2j * np.pi * f / RATE)
    head = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z**2) / (
        1 - 1.69065929318241 * z + 0.73248077421585 * z**2
    )
    low = (1 - 2 * z + z**2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z**2)
    return head * low


def _power(x: Sound) -> Sound:
    """Of both sides together, for every 100 ms."""
    weighted = shape(x, _k_weight) ** 2
    both = 2 * weighted if x.ndim == 1 else weighted.sum(axis=1)
    step = RATE // 10
    whole = np.pad(both, (0, max(4 * step - len(both), 0)))
    return whole[: len(whole) // step * step].reshape(-1, step).mean(axis=1)


def loudness(x: Sound) -> float:
    """Integrated loudness in LUFS after BS.1770-4: pauses do not count."""
    steps = _power(x)
    blocks = np.convolve(steps, np.ones(4) / 4, "valid")
    loud = blocks[blocks > 10 ** ((-70 + 0.691) / 10)]
    if not len(loud):
        return SILENCE_DB
    loud = loud[loud > loud.mean() / 10]
    return float(-0.691 + 10 * np.log10(loud.mean()))


def momentary(x: Sound) -> float:
    """Loudest 400 ms in LUFS."""
    top = np.convolve(_power(x), np.ones(4) / 4, "valid").max()
    return float(-0.691 + 10 * np.log10(max(top, 1e-12)))


_TAPS = 32
_grid = np.arange(-_TAPS // 2 * 4, _TAPS // 2 * 4) / 4
_SINC = np.sinc(_grid) * np.kaiser(len(_grid), 8.0)


def between(x: Sound) -> Sound:
    """The highest level at each sample or in the three steps that follow it, as a loudspeaker draws the curve."""
    if x.ndim == 2:
        return np.maximum(between(x[:, 0]), between(x[:, 1]))
    top = np.abs(x)
    for step in range(1, 4):
        # y(t + step/4) = sum of x[n] * sinc(t + step/4 - n)
        taps = _SINC[step::4]
        top = np.maximum(top, np.abs(np.convolve(x, taps)[_TAPS // 2 : _TAPS // 2 + len(x)]))
    return top


def true_peak(x: Sound) -> float:
    return db(between(x).max()) if len(x) else SILENCE_DB


# --- level --------------------------------------------------------------------------------------


def lowest(x: Sound, reach: int) -> Sound:
    """The lowest value within `reach` samples to both sides."""
    size = 2 * reach + 1
    full = np.pad(x, (reach, reach + (-(len(x) + 2 * reach)) % size), constant_values=np.inf)
    pieces = full.reshape(-1, size)
    left = np.minimum.accumulate(pieces, axis=1).ravel()
    right = np.minimum.accumulate(pieces[:, ::-1], axis=1)[:, ::-1].ravel()
    return np.minimum(right[: len(x)], left[size - 1 : size - 1 + len(x)])


def smooth(x: Sound, size: int) -> Sound:
    """Mean over `size` samples around each one, with the outer values continued."""
    half = size // 2
    total = np.cumsum(np.concatenate([[0.0], np.pad(x, (half, size - 1 - half), mode="edge")]))
    return (total[size:] - total[:-size]) / size


def limit(x: Sound, ceiling_db: float, look_ms: float = 4.0) -> Sound:
    """Takes back single peaks above the ceiling, early and slowly enough not to crackle."""
    want = np.minimum(1.0, gain(ceiling_db) / np.maximum(between(x), 1e-9))
    if want.min() >= 1.0:
        return x
    reach = round(look_ms / 1000 * RATE)
    return x * smooth(lowest(want, reach), 2 * (reach // 2) + 1)


# --- files --------------------------------------------------------------------------------------


def write_wav(path: Path, x: Sound) -> None:
    values = np.round(np.clip(x, -1.0, 1.0) * (2**23 - 1)).astype("<i4")
    raw = values.reshape(-1, 1).view(np.uint8).reshape(-1, 4)[:, :3]
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1 if x.ndim == 1 else x.shape[1])
        file.setsampwidth(3)
        file.setframerate(RATE)
        file.writeframes(raw.tobytes())


def read_wav(path: Path) -> Sound:
    with wave.open(str(path), "rb") as file:
        channels, width, rate = file.getnchannels(), file.getsampwidth(), file.getframerate()
        if width != 3 or rate != RATE:
            raise ValueError(f"{path.name} is not a sound file of this worker")
        raw = np.frombuffer(file.readframes(file.getnframes()), np.uint8).reshape(-1, 3)
    values = np.zeros((len(raw), 4), np.uint8)
    values[:, 1:] = raw
    x = values.view("<i4").ravel() / 2**31
    return x if channels == 1 else x.reshape(-1, channels)
