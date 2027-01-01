"""Both waves on one axis and, below them on the same scale, their sum."""

from __future__ import annotations

from typing import Any

from lib import nodes, style
from lib.stage import Segment, Stage

from . import common

UNIT_PX = 62
ROW_PAIR, ROW_SUM = 592, 868
PROBE_X = 765
TOP, BOTTOM = ROW_PAIR - UNIT_PX, ROW_SUM + 2 * UNIT_PX


def build(stage: Stage, segment: Segment, params: dict[str, Any]) -> None:
    common.drive_waves(stage, segment, params)
    common.headline(stage, segment, params["headline"])
    k = common.wave_number(params)
    a, b = params["amplitude_a"], params["amplitude_b"]
    span = common.span(stage, segment)
    shared = {"k": k, "unit_px": UNIT_PX}

    label_y, sum_y = TOP - 20, ROW_SUM - 2 * UNIT_PX - 26
    for name, text, x, y, color in (
        ("A", "Wave A", style.SAFE_LEFT, label_y, style.WAVE_A),
        ("B", "Wave B", style.SAFE_LEFT + 230, label_y, style.WAVE_B),
        ("sum", "A + B", style.SAFE_LEFT, sum_y, style.SUM),
    ):
        times = common.span(stage, segment, wave_b=name == "B")
        stage.text(f"TXT_label_{name}_{segment.first}", text, size=52, bold=True, x=x, y=y, color=color, **times)
    stage.text(f"TXT_height_{segment.first}", "Amplitude", size=48, x=330, y=sum_y, color=style.MUTED, **span)
    tree = nodes.amplitude_readout(
        f"NG_height_{segment.first}", segment.control, stage.material, a=a, b=b, size=60 * stage.em, font=stage.bold,
        joins=segment.join is not None,
    )  # fmt: skip
    stage.readout(f"NUM_height_{segment.first}", tree, size=60, x=592, y=sum_y, color=style.TEXT, **span)
    common.phase_row(stage, segment)

    # A is drawn wider and behind B, so that both stay visible while they coincide.
    common.curve(
        stage, segment, "A", y=ROW_PAIR, a=a, b=0.0, color=style.WAVE_A, slant=style.RISING, line_px=15, **shared
    )
    common.curve(
        stage, segment, "B", y=ROW_PAIR, a=0.0, b=b, color=style.WAVE_B, slant=style.FALLING, depth=-0.05, **shared
    )
    common.curve(stage, segment, "sum", y=ROW_SUM, a=a, b=b, color=style.SUM, line_px=style.RESULT_PX, **shared)

    # One place, three heights: what the sum does there is what A and B add up to.
    stage.rectangle(
        f"PROBE_{segment.first}", width=3, height=BOTTOM - TOP, x=PROBE_X, y=(TOP + BOTTOM) / 2,
        depth=0.3, color=style.MUTED, alpha=0.5, **common.span_at(stage, segment, PROBE_X),
    )  # fmt: skip
    common.dot(stage, segment, "A", x=PROBE_X, y=ROW_PAIR, a=a, b=0.0, **shared)
    common.dot(stage, segment, "B", x=PROBE_X, y=ROW_PAIR, a=0.0, b=b, **shared)
    common.dot(stage, segment, "sum", x=PROBE_X, y=ROW_SUM, a=a, b=b, discs=style.RESULT_POINT, **shared)
