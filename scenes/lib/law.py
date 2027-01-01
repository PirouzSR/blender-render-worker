"""The physics on screen, without Blender, so it can be tested on its own.

    y_A = a sin(kx - wt)
    y_B = b sin(kx - wt + phi)

Everything drawn (curves, dots, read-outs) follows from these two lines.
"""

from __future__ import annotations

import math

TAU = math.tau

# Shares of a scene. app/sound/timeline.py knows them too, so that a sound comes with what it belongs to.
HOLD = 0.22  # the phase rests so long before and after it glides
POINT_FIRST, POINT_STEP, CAVEAT_EXTRA = 0.06, 0.10, 0.12  # arrival of the points and of the caveat behind them


def displacement(amplitude: float, theta: float, phi: float = 0.0) -> float:
    return amplitude * math.sin(theta + phi)


def superposition(a: float, b: float, theta: float, phi: float) -> float:
    return displacement(a, theta) + displacement(b, theta, phi)


def resultant_amplitude(a: float, b: float, phi: float) -> float:
    """Amplitude of the sum of two sines of equal frequency: sqrt(a^2 + b^2 + 2ab cos phi)."""
    return math.sqrt(max(a * a + b * b + 2 * a * b * math.cos(phi), 0.0))


def smooth(t: float) -> float:
    """0 to 1 with zero speed and zero acceleration at both ends."""
    t = min(max(t, 0.0), 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)


def phase_deg(progress: float, start: float, end: float, hold_in: float, hold_out: float) -> float:
    """Phase difference over a scene: rest, glide, rest. All arguments but the angles are shares of the scene."""
    glide = 1.0 - hold_in - hold_out
    return start + (end - start) * smooth((progress - hold_in) / glide)


def part_done(seconds: float, span: tuple[float, float]) -> float:
    """0 before the span, 1 after it, smooth in between. The sound follows the same line, see app/sound/tones.py."""
    return smooth((seconds - span[0]) / (span[1] - span[0]))


def pen(seconds: float, span: tuple[float, float]) -> float:
    """How much of the curves is drawn, from 0 to 1, at the steady speed of a hand."""
    return min(max((seconds - span[0]) / (span[1] - span[0]), 0.0), 1.0)
