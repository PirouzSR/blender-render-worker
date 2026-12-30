"""Checks the built scene before a single frame is rendered: is the physics right, is the text readable?"""

from __future__ import annotations

from typing import Any

import bpy

from . import law, style
from .stage import Curve, Item, SceneError, Stage
from .style import CANVAS_H, CANVAS_W, PX

CURVE_TOLERANCE_PX = 0.5


def run(stage: Stage) -> dict[str, Any]:
    """Raises SceneError on the first problem, else returns what was measured."""
    return {"curves": [_check_curve(c) for c in stage.curves], "texts": _check_texts(stage)}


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
            expected = law.superposition(curve.a, curve.b, theta, segment.phi(frame))
            worst = max(worst, abs(middle.z - expected) / PX)
    if worst > CURVE_TOLERANCE_PX:
        raise SceneError("physics_mismatch", f"{curve.obj.name} is up to {worst:.1f} px away from the wave equation")
    return {"object": curve.obj.name, "max_error_px": round(worst, 4)}


def _check_texts(stage: Stage) -> list[dict[str, Any]]:
    report, boxes = [], []
    for item in stage.items:
        if item.em_px < style.MIN_TEXT_PX:
            raise SceneError("text_too_small", f"{item.obj.name} is only {item.em_px:g} px high")
        box = _box_over_time(item)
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
    return report


def _box_over_time(item: Item) -> tuple[float, float, float, float]:
    """Largest box in canvas pixels while the text is on screen; numbers change their width."""
    boxes = []
    for frame in _samples(item.first, item.last):
        bpy.context.scene.frame_set(frame)
        evaluated, mesh = _evaluated(item.obj)
        points = [item.obj.matrix_world @ v.co for v in mesh.vertices]
        evaluated.to_mesh_clear()
        if not points:
            raise SceneError("geometry_missing", f"{item.obj.name} shows no letters on frame {frame}")
        xs, ys = [p.x / PX + CANVAS_W / 2 for p in points], [CANVAS_H / 2 - p.z / PX for p in points]
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _overlap(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
