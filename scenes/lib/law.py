"""The physics on screen, without Blender, so it can be tested on its own.

    y_A = a sin(kx - wt)
    y_B = b sin(kx - wt + phi)

Everything drawn (curves, dots, read-outs) follows from these two lines.
"""

from __future__ import annotations

import math

TAU = math.tau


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
