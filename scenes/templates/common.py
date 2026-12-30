"""What the two wave scenes share: the law of motion, the curves and the headline."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import bpy

from lib import audit, law, nodes, style
from lib.stage import Curve, Segment, Stage, key

DRAWN_WIDTH = (style.CANVAS_W + 40) * style.PX  # the curves run off both sides of the picture
DIAL_X, DIAL_Y, DIAL_R = 162, 1054, 40
HOLD_IN, HOLD_OUT = 0.22, 0.22  # share of the scene in which the phase rests before and after it glides


def wave_number(params: dict[str, Any]) -> float:
    return math.tau * params["cycles_visible"] / (style.CANVAS_W * style.PX)


def drive_waves(stage: Stage, segment: Segment, params: dict[str, Any]) -> None:
    start, end = params["phase_start_deg"], params["phase_end_deg"]
    speed = math.tau * params["cycles_per_second"]
    stage.drive(
        segment,
        wt=lambda frame: speed * segment.seconds(frame),
        phi=lambda frame: math.radians(law.phase_deg(segment.progress(frame), start, end, HOLD_IN, HOLD_OUT)),
    )


def headline(stage: Stage, segment: Segment, text: str) -> None:
    baseline = 346
    title = stage.text(
        f"TXT_title_{segment.first}", text, size=style.HEADLINE_PX, x=style.SAFE_LEFT, y=baseline, color=style.TEXT,
        bold=True, max_lines=2, first=segment.first, last=segment.last, **fades(stage, segment),
    )  # fmt: skip
    bpy.context.view_layer.update()
    top = baseline - max(corner[1] for corner in title.bound_box) / style.PX
    title.location.z -= max(style.SAFE_TOP + 1 - top, 0) * style.PX  # room for the accent of an "Ü"


def fades(stage: Stage, segment: Segment) -> dict[str, bool]:
    """The film neither starts nor ends on an empty picture."""
    return {"fade_in": segment.first > 1, "fade_out": segment.last < stage.scene.frame_end}


def curve(
    stage: Stage, segment: Segment, name: str, *, y: float, a: float, b: float, k: float, color: str,
    unit_px: float, depth: float = 0.0, slant: int = 0, line_px: float = style.LINE_PX,
) -> None:  # fmt: skip
    """A wave and its axis. `a` and `b` are relative amplitudes. A slant (style.RISING, style.FALLING) hatches the area
    between them and leaves the texts free that are already on the stage, so write the texts first."""
    unit = unit_px * style.PX
    span = {"first": segment.first, "last": segment.last, **fades(stage, segment)}
    label = f"{name}_{segment.first}"
    stage.rectangle(
        f"AXIS_{label}", width=style.CANVAS_W, height=style.AXIS_PX, x=540, y=y, depth=depth + 0.4,
        color=style.AXIS, **span,
    )  # fmt: skip
    shape = {"width": DRAWN_WIDTH, "a": a * unit, "b": b * unit, "k": k}
    band = stage.nodes(
        f"WAVE_{label}",
        nodes.ribbon(f"NG_wave_{label}", segment.control, stage.material, thickness=line_px * style.PX, **shape),
        x=540, y=y, depth=depth, color=color, **span,
    )  # fmt: skip
    area = None
    if slant:
        texts = [audit.box_over_time(item) for item in stage.items if item.during(segment)]
        clear = [tuple(side * style.PX for side in box) for box in audit.boxes_on_area(texts, y, (a + b) * unit_px)]
        tree = nodes.hatching(
            f"NG_hatching_{label}", segment.control, stage.material, slant=slant, pitch=style.HATCH_PITCH_PX * style.PX,
            thickness=style.HATCH_PX * style.PX, clear=clear, **shape,
        )  # fmt: skip
        area = stage.nodes(
            f"HATCH_{label}", tree, x=540, y=y, depth=depth + 0.2, color=color, alpha=style.HATCH_ALPHA, **span
        )
    stage.curves.append(Curve(band, segment, a * unit, b * unit, k, area, slant))


def dot(
    stage: Stage, segment: Segment, name: str, *, x: float, y: float, a: float, b: float, k: float, unit_px: float,
    discs: Iterable[tuple[float, str]] = style.POINT,
) -> None:  # fmt: skip
    """A point that rides on the curve."""
    unit = unit_px * style.PX
    for i, (radius, color) in enumerate(discs):
        tree = nodes.rider(
            f"NG_dot_{name}_{i}_{segment.first}", segment.control, stage.material,
            x=(x - 540) * style.PX, a=a * unit, b=b * unit, k=k, radius=radius * style.PX,
        )  # fmt: skip
        stage.nodes(
            f"DOT_{name}_{i}_{segment.first}", tree, x=540, y=y, depth=-0.5 - 0.05 * i, color=color,
            first=segment.first, last=segment.last, **fades(stage, segment),
        )  # fmt: skip


def phase_row(stage: Stage, segment: Segment) -> None:
    """A dial and a number for the phase shift. One full turn of the dial is one wavelength."""
    span = {"first": segment.first, "last": segment.last, **fades(stage, segment)}
    place = {"x": DIAL_X, "y": DIAL_Y, **span}
    stage.ring(f"DIAL_ring_{segment.first}", radius=DIAL_R, thickness=4, depth=0.2, color=style.AXIS, **place)
    length = DIAL_R - 5
    for name, color, depth in (("A", style.WAVE_A, 0.1), ("B", style.WAVE_B, 0.0)):
        hand = stage.rectangle(
            f"DIAL_{name}_{segment.first}", width=length, height=8, depth=depth, color=color, **place
        )
        for vertex in hand.data.vertices:  # turn about one end instead of the middle
            vertex.co.x += length * style.PX / 2
        if name == "B":
            # Seen from the front, a positive turn about Y runs clockwise; angles count the other way.
            frames = range(segment.first, segment.last + 1)
            key(hand, "rotation_euler", 1, [(f, -segment.phi(f)) for f in frames])
    stage.ring(f"DIAL_hub_{segment.first}", radius=8, thickness=8, depth=-0.1, color=style.TEXT, **place)
    stage.text(f"TXT_phase_{segment.first}", "Phase shift", size=52, x=244, y=1072, color=style.MUTED, **span)
    tree = nodes.phase_readout(
        f"NG_phase_{segment.first}", segment.control, stage.material, size=76 * stage.em, font=stage.bold
    )
    stage.readout(f"NUM_phase_{segment.first}", tree, size=76, x=538, y=1081, color=style.TEXT, **span)
