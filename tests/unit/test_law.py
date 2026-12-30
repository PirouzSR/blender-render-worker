import itertools
import math

import pytest

from lib import law


@pytest.mark.parametrize("a", [0.3, 1.0])
@pytest.mark.parametrize("b", [0.3, 0.8, 1.0])
@pytest.mark.parametrize("degrees", [0, 60, 120, 170, 180, 270])
def test_amplitude_formula_matches_the_curve(a, b, degrees):
    phi = math.radians(degrees)
    peak = max(law.superposition(a, b, math.tau * i / 20_000, phi) for i in range(20_000))
    assert peak == pytest.approx(law.resultant_amplitude(a, b, phi), abs=1e-6)


def test_special_cases():
    assert law.resultant_amplitude(1, 1, 0) == 2
    assert law.resultant_amplitude(1, 1, math.pi) == pytest.approx(0, abs=1e-7)
    assert law.resultant_amplitude(1, 0.8, math.pi) == pytest.approx(0.2)
    assert law.resultant_amplitude(1, 1, math.radians(170)) == pytest.approx(2 * math.cos(math.radians(85)))


def test_phase_rests_glides_and_rests():
    phase = [law.phase_deg(i / 100, 0, 180, 0.22, 0.22) for i in range(101)]
    assert phase[0] == phase[22] == 0
    assert phase[78] == phase[100] == 180
    assert phase[50] == pytest.approx(90)
    assert all(b >= a for a, b in itertools.pairwise(phase))
