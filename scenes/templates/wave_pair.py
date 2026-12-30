"""Two waves above each other; B slides against A while a dial shows the phase shift."""

from __future__ import annotations

from typing import Any

from lib import style
from lib.stage import Segment, Stage

from . import common

UNIT_PX = 88
ROW_A, ROW_B = 633, 888


def build(stage: Stage, segment: Segment, params: dict[str, Any]) -> None:
    common.drive_waves(stage, segment, params)
    common.headline(stage, segment, params["headline"])
    k = common.wave_number(params)
    a, b = params["amplitude_a"], params["amplitude_b"]
    span = {"first": segment.first, "last": segment.last, **common.fades(stage, segment)}

    for name, row, color in (("A", ROW_A, style.WAVE_A), ("B", ROW_B, style.WAVE_B)):
        stage.text(
            f"TXT_label_{name}_{segment.first}", f"Wave {name}", size=52, bold=True,
            x=style.SAFE_LEFT, y=row - UNIT_PX - 20, color=color, **span,
        )  # fmt: skip
    common.phase_row(stage, segment)
    shared = {"k": k, "unit_px": UNIT_PX}
    common.curve(stage, segment, "A", y=ROW_A, a=a, b=0.0, color=style.WAVE_A, slant=style.RISING, **shared)
    common.curve(stage, segment, "B", y=ROW_B, a=0.0, b=b, color=style.WAVE_B, slant=style.FALLING, **shared)
