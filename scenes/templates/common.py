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


def wave_number(params: dict[str, Any]) -> float:
    return math.tau * params["cycles_visible"] / (style.CANVAS_W * style.PX)


def drive_waves(stage: Stage, segment: Segment, params: dict[str, Any]) -> None:
    start, end = params["phase_start_deg"], params["phase_end_deg"]
    speed = math.tau * params["cycles_per_second"]

    def phase(frame: int) -> float:
        if not segment.timed:
            return law.phase_deg(segment.progress(frame), start, end, law.HOLD, law.HOLD)
        return start + (end - start) * law.part_done(segment.seconds(frame), segment.glide) if segment.glide else start

    stage.drive(segment, wt=lambda frame: speed * segment.seconds(frame), phi=lambda frame: math.radians(phase(frame)))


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


def span(stage: Stage, segment: Segment, *, wave_b: bool = False) -> dict[str, Any]:
    """The whole scene, or for what belongs to wave B from the moment in which it comes in."""
    times = {"first": segment.first, "last": segment.last, **fades(stage, segment)}
    if wave_b and segment.join:
        times |= {"first": segment.b_first, "fade_in": True}
    return times


def span_at(stage: Stage, segment: Segment, x: float, *, wave_b: bool = False) -> dict[str, Any]:
    """For what stands on the curves at pixel x: not before the pen has come by."""
    times = span(stage, segment, wave_b=wave_b)
    drawn = segment.drawn((x - 540) * style.PX / DRAWN_WIDTH + 0.5)
    return times | {"first": drawn, "fade_in": True} if drawn > times["first"] else times


def curve(
    stage: Stage, segment: Segment, name: str, *, y: float, a: float, b: float, k: float, color: str,
    unit_px: float, depth: float = 0.0, slant: int = 0, line_px: float = style.LINE_PX,
) -> None:  # fmt: skip
    """A wave and its axis. `a` and `b` are relative amplitudes. A slant (style.RISING, style.FALLING) hatches the area
    between them and leaves the texts free that are already on the stage, so write the texts first."""
    unit = unit_px * style.PX
    joins = bool(segment.join and b)
    times = span(stage, segment, wave_b=not a)
    label = f"{name}_{segment.first}"
    stage.rectangle(
        f"AXIS_{label}", width=style.CANVAS_W, height=style.AXIS_PX, x=540, y=y, depth=depth + 0.4,
        color=style.AXIS, **times,
    )  # fmt: skip
    shape = {"width": DRAWN_WIDTH, "a": a * unit, "b": b * unit, "k": k, "joins": joins, "draws": bool(segment.draw)}
    band = stage.nodes(
        f"WAVE_{label}",
        nodes.ribbon(f"NG_wave_{label}", segment.control, stage.material, thickness=line_px * style.PX, **shape),
        x=540, y=y, depth=depth, color=color, **times,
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
            f"HATCH_{label}", tree, x=540, y=y, depth=depth + 0.2, color=color, alpha=style.HATCH_ALPHA, **times
        )
    stage.curves.append(Curve(band, segment, a * unit, b * unit, k, area, slant, joins))


def dot(
    stage: Stage, segment: Segment, name: str, *, x: float, y: float, a: float, b: float, k: float, unit_px: float,
    discs: Iterable[tuple[float, str]] = style.POINT,
) -> None:  # fmt: skip
    """A point that rides on the curve."""
    unit = unit_px * style.PX
    for i, (radius, color) in enumerate(discs):
        tree = nodes.rider(
            f"NG_dot_{name}_{i}_{segment.first}", segment.control, stage.material,
            x=(x - 540) * style.PX, a=a * unit, b=b * unit, k=k, radius=radius * style.PX, joins=bool(segment.join and b),
        )  # fmt: skip
        stage.nodes(
            f"DOT_{name}_{i}_{segment.first}", tree, x=540, y=y, depth=-0.5 - 0.05 * i, color=color,
            **span_at(stage, segment, x, wave_b=not a),
        )  # fmt: skip


def phase_row(stage: Stage, segment: Segment) -> None:
    """A dial and a number for the phase shift. One full turn of the dial is one wavelength."""
    whole, with_b = span(stage, segment), span(stage, segment, wave_b=True)
    place = {"x": DIAL_X, "y": DIAL_Y}
    stage.ring(f"DIAL_ring_{segment.first}", radius=DIAL_R, thickness=4, depth=0.2, color=style.AXIS, **place, **whole)
    length = DIAL_R - 5
    for name, color, depth in (("A", style.WAVE_A, 0.1), ("B", style.WAVE_B, 0.0)):
        hand = stage.rectangle(
            f"DIAL_{name}_{segment.first}",
            width=length,
            height=8,
            depth=depth,
            color=color,
            **place,
            **(with_b if name == "B" else whole),
        )
        for vertex in hand.data.vertices:  # turn about one end instead of the middle
            vertex.co.x += length * style.PX / 2
        if name == "B":
            # Seen from the front, a positive turn about Y runs clockwise; angles count the other way.
            frames = range(segment.first, segment.last + 1)
            key(hand, "rotation_euler", 1, [(f, -segment.phi(f)) for f in frames])
    stage.ring(f"DIAL_hub_{segment.first}", radius=8, thickness=8, depth=-0.1, color=style.TEXT, **place, **whole)
    stage.text(f"TXT_phase_{segment.first}", "Phase shift", size=52, x=244, y=1072, color=style.MUTED, **whole)
    tree = nodes.phase_readout(
        f"NG_phase_{segment.first}", segment.control, stage.material, size=76 * stage.em, font=stage.bold
    )
    stage.readout(f"NUM_phase_{segment.first}", tree, size=76, x=538, y=1081, color=style.TEXT, **with_b)
