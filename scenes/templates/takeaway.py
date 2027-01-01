"""A headline, one to four numbered points that arrive one after the other, and a caveat."""

from __future__ import annotations

import math
from typing import Any

import bpy

from lib import law, style
from lib.stage import Segment, Stage

from . import common

FIRST_ROW, ROW_STEP = 530, 100
CHIP_R = 34
TEXT_X = style.SAFE_LEFT + 2 * CHIP_R + 28


def build(stage: Stage, segment: Segment, params: dict[str, Any]) -> None:
    common.headline(stage, segment, params["headline"])
    fade_out = common.fades(stage, segment)["fade_out"]
    points, caveat = params["points"], params["caveat"]

    def arrival(number: int, share: float) -> dict[str, Any]:
        first = segment.first + round(share * segment.frames)
        if segment.arrivals:  # with the voice
            first = segment.first + math.ceil(segment.arrivals[number] * segment.fps - 1e-6)
        return {"first": first, "last": segment.last, "fade_out": fade_out}

    for i, point in enumerate(points):
        y, timing = FIRST_ROW + i * ROW_STEP, arrival(i, law.POINT_FIRST + law.POINT_STEP * i)
        name, chip_x = f"{segment.first}_{i + 1}", style.SAFE_LEFT + CHIP_R
        stage.ring(
            f"CHIP_{name}", radius=CHIP_R, thickness=CHIP_R, x=chip_x, y=y, depth=0.0, color=style.WAVE_A, **timing
        )
        stage.text(
            f"TXT_chip_{name}", str(i + 1), size=46, bold=True, align="CENTER", x=chip_x, y=y + 17,
            color=style.BACKGROUND, **timing,
        )  # fmt: skip
        stage.text(
            f"TXT_point_{name}", point, size=64, x=TEXT_X, y=y + 23, color=style.TEXT,
            max_width=style.SAFE_RIGHT_LOWER - TEXT_X, **timing,
        )  # fmt: skip

    if caveat:
        y, count = FIRST_ROW + len(points) * ROW_STEP + 26, len(points)
        timing = arrival(count, law.CAVEAT_EXTRA + law.POINT_STEP * count)
        margin = 16
        stage.text(
            f"TXT_caveat_{segment.first}", caveat, size=54, x=style.SAFE_LEFT + margin, y=y, color=style.TEXT,
            max_width=style.SAFE_RIGHT_LOWER - style.SAFE_LEFT - margin, max_lines=3, **timing,
        )  # fmt: skip
        text = stage.items[-1]
        # Yellow letters would be unreadable on paper, so the yellow goes behind dark ones like a highlighter.
        bpy.context.view_layer.update()
        width = max(corner[0] for corner in text.obj.bound_box) / style.PX + 2 * margin
        height = (text.obj.data.body.count("\n") + 1) * style.LINE_HEIGHT_EM * text.em_px
        stage.rectangle(
            f"BAR_{segment.first}", width=width, height=height, x=style.SAFE_LEFT + width / 2,
            y=y - 0.9 * text.em_px + height / 2, depth=0.0, color=style.ACCENT, **timing,
        )  # fmt: skip
