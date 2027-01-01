"""Checks the built scene before a single frame is rendered: is the physics right, is the text readable?"""

from __future__ import annotations

import math
from typing import Any

import bpy

from . import law, style
from .stage import Curve, Item, SceneError, Stage
from .style import CANVAS_H, CANVAS_W, PX

Box = tuple[float, float, float, float]  # four sides in canvas pixels

CURVE_TOLERANCE_PX = 0.5
HATCHED_SHARE = 0.8, 1.2  # of the area; few lines give 0.91 to 1.09 of it, depending on where the wave is


def run(stage: Stage) -> dict[str, Any]:
    """Raises SceneError on the first problem, else returns what was measured."""
    curves = [_check_curve(c) for c in stage.curves]
    boxes, texts = _check_texts(stage)
    hatching = [_check_hatching(c, boxes) for c in stage.curves if c.hatching]
    return {"curves": curves, "hatching": hatching, "texts": texts}


def _samples(first: int, last: int, count: int = 5) -> list[int]:
    return sorted({first + round((last - first) * i / (count - 1)) for i in range(count)})


def _evaluated(obj: bpy.types.Object) -> tuple[Any, bpy.types.Mesh]:
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return evaluated, evaluated.to_mesh()


def _check_curve(curve: Curve) -> dict[str, Any]:
    """The middle of the drawn band has to follow the law, on several frames and along the whole curve."""
    segment, worst = curve.segment, 0.0
    for frame in _samples(segment.first, segment.last):
        bpy.context.scene.frame_set(frame)
        evaluated, mesh = _evaluated(curve.obj)
        points = [v.co.copy() for v in mesh.vertices]
        evaluated.to_mesh_clear()
        if len(points) < 4:
            raise SceneError("geometry_missing", f"{curve.obj.name} has no geometry on frame {frame}")
        for low, high in zip(points[::2], points[1::2], strict=True):
            middle = (low + high) / 2
            theta = curve.k * middle.x - segment.wt(frame)
            expected = law.superposition(curve.a, curve.b_at(frame), theta, segment.phi(frame))
            worst = max(worst, abs(middle.z - expected) / PX)
    if worst > CURVE_TOLERANCE_PX:
        raise SceneError("physics_mismatch", f"{curve.obj.name} is up to {worst:.1f} px away from the wave equation")
    return {"object": curve.obj.name, "max_error_px": round(worst, 4)}


def _check_hatching(curve: Curve, texts: list[tuple[Item, Box]]) -> dict[str, Any]:
    """The lines keep their places on the paper, end at the curve or its axis, fill the area and spare the texts."""
    segment, name = curve.segment, curve.hatching.name
    spacing = style.HATCH_PITCH_PX * math.sqrt(2)  # of the lines, along the axis
    axis_y, reach = CANVAS_H / 2 - curve.obj.location.z / PX, (curve.a + curve.b) / PX
    holes = boxes_on_area([box for item, box in texts if item.during(segment)], axis_y, reach)
    # Before that, there is no area to fill.
    frames = _samples(max(segment.b_whole if curve.joins else segment.first, segment.drawn()), segment.last)
    # The next frame too: a slip by whole distances between two samples would look like standing still.
    frames = sorted({*frames, *(frame + 1 for frame in frames[:-1])})
    worst, shares = 0.0, []
    for frame in frames:
        bpy.context.scene.frame_set(frame)

        def span(x: float, frame: int = frame) -> tuple[float, float]:
            theta = curve.k * x * PX - segment.wt(frame)
            height = law.superposition(curve.a, curve.b_at(frame), theta, segment.phi(frame)) / PX
            return min(height, 0.0), max(height, 0.0)

        filled = area = 0.0
        for (x0, z0), (x1, z1) in _pieces(curve):
            for x, z in ((x0, z0), (x1, z1)):
                foot = (x - curve.slant * z) / spacing
                low, high = span(x)
                worst = max(worst, abs(foot - round(foot)) * spacing, low - z, z - high)
            x, z = (x0 + x1) / 2, (z0 + z1) / 2
            if any(left < x < right and bottom < z < top for left, bottom, right, top in holes):
                raise SceneError("text_overlap", f"{name} runs through a text on frame {frame}")
            if abs(x) < CANVAS_W / 2:
                filled += math.dist((x0, z0), (x1, z1)) * style.HATCH_PITCH_PX
        for x in range(-CANVAS_W // 2, CANVAS_W // 2):
            low, high = span(x)
            covered = (min(high, top) - max(low, bottom) for left, bottom, right, top in holes if left < x < right)
            area += high - low - sum(part for part in covered if part > 0)
        shares.append(filled / area)
    if worst > CURVE_TOLERANCE_PX:
        raise SceneError("physics_mismatch", f"{name} is up to {worst:.1f} px away from where its lines belong")
    if min(shares) < HATCHED_SHARE[0] or max(shares) > HATCHED_SHARE[1]:
        raise SceneError("geometry_missing", f"{name} fills {min(shares):.0%} to {max(shares):.0%} of its area")
    return {"object": name, "max_error_px": round(worst, 4), "filled": [round(min(shares), 3), round(max(shares), 3)]}


def boxes_on_area(texts: list[Box], axis_y: float, reach: float) -> list[Box]:
    """Texts, with a margin, that stand on the area of a curve. Left, bottom, right, top from the middle of its axis."""
    margin, boxes = style.LABEL_MARGIN_PX, []
    for left, top, right, bottom in texts:
        if top - margin < axis_y + reach and bottom + margin > axis_y - reach:
            middle = CANVAS_W / 2
            boxes.append(
                (left - margin - middle, axis_y - bottom - margin, right + margin - middle, axis_y - top + margin)
            )
    return boxes


def _pieces(curve: Curve) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Both ends of every piece of a hatching line as it is drawn now, in pixels from the middle of the axis."""
    evaluated, mesh = _evaluated(curve.hatching)
    shift = curve.obj.matrix_world.inverted() @ curve.hatching.matrix_world
    points = [shift @ v.co / PX for v in mesh.vertices]
    quads = [[points[i] for i in face.vertices] for face in mesh.polygons]
    evaluated.to_mesh_clear()
    ends = [((a + b) / 2, (c + d) / 2) for a, b, c, d in quads]
    return [((low.x, low.z), (high.x, high.z)) for low, high in ends]


def _check_texts(stage: Stage) -> tuple[list[tuple[Item, Box]], list[dict[str, Any]]]:
    report, boxes = [], []
    for item in stage.items:
        if item.em_px < style.MIN_TEXT_PX:
            raise SceneError("text_too_small", f"{item.obj.name} is only {item.em_px:g} px high")
        box = box_over_time(item)
        left, top, right, bottom = box
        limit = style.SAFE_RIGHT_LOWER if bottom > style.BUTTONS_FROM else style.SAFE_RIGHT_UPPER
        if left < style.SAFE_LEFT or right > limit or top < style.SAFE_TOP or bottom > style.CAPTION_TOP:
            raise SceneError(
                "outside_safe_area",
                f"{item.obj.name} covers x {left:.0f}-{right:.0f}, y {top:.0f}-{bottom:.0f}; allowed is "
                f"x {style.SAFE_LEFT}-{limit}, y {style.SAFE_TOP}-{style.CAPTION_TOP}",
            )
        for other, other_box in boxes:
            together = item.first <= other.last and other.first <= item.last
            if together and _overlap(box, other_box):
                raise SceneError("text_overlap", f"{item.obj.name} and {other.obj.name} cover each other")
        boxes.append((item, box))
        report.append(
            {"object": item.obj.name, "em_px": item.em_px, "box_px": [round(v) for v in box],
             "frames": [item.first, item.last]}
        )  # fmt: skip
    return boxes, report


def box_over_time(item: Item) -> Box:
    """Largest box in canvas pixels while the text is on screen. Only the numbers change."""
    boxes = []
    for frame in [item.first] if item.obj.type == "FONT" else _samples(item.first, item.last):
        bpy.context.scene.frame_set(frame)
        evaluated, mesh = _evaluated(item.obj)
        points = [item.obj.matrix_world @ v.co for v in mesh.vertices]
        evaluated.to_mesh_clear()
        if not points:
            raise SceneError("geometry_missing", f"{item.obj.name} shows no letters on frame {frame}")
        xs, ys = [p.x / PX + CANVAS_W / 2 for p in points], [CANVAS_H / 2 - p.z / PX for p in points]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overlap(a: Box, b: Box) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
