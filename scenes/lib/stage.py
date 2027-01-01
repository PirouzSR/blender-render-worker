"""An empty film stage: camera, colours, text, fades. Scene templates put their objects on it."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import bpy

from . import law, style
from .style import CANVAS_H, CANVAS_W, PX

FADE_S = 0.35


class SceneError(Exception):
    """The brief cannot be drawn well. Ends the job with this code instead of rendering a bad film."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class Item:
    """An object and the frames in which the viewer sees it completely."""

    obj: bpy.types.Object
    first: int
    last: int
    is_text: bool = False
    em_px: float = 0.0

    def during(self, segment: Segment) -> bool:
        return self.first <= segment.last and segment.first <= self.last


@dataclass(slots=True)
class Curve:
    """What the audit compares: the drawn band of `obj` and its hatching against law.superposition."""

    obj: bpy.types.Object
    segment: Segment
    a: float
    b: float
    k: float
    hatching: bpy.types.Object | None = None
    slant: int = 0
    joins: bool = False  # b grows from nothing while wave B comes in

    def b_at(self, frame: int) -> float:
        return self.b * self.segment.share_of_b(frame) if self.joins else self.b


@dataclass(slots=True)
class Segment:
    """One scene of the brief on the common timeline."""

    first: int
    last: int
    fps: int
    control: bpy.types.Object
    wt: Callable[[int], float] = field(default=lambda _frame: 0.0)
    phi: Callable[[int], float] = field(default=lambda _frame: 0.0)
    # Seconds after the start of the scene, only in a film with sound: the picture then follows the voice.
    timed: bool = False
    glide: tuple[float, float] | None = None  # the phase changes
    join: tuple[float, float] | None = None  # wave B comes in; until then only A is there
    draw: tuple[float, float] | None = None  # the curves are drawn from left to right
    arrivals: tuple[float, ...] | None = None  # of the points of a takeaway

    @property
    def b_first(self) -> int:
        """First frame with wave B."""
        return self.first if self.join is None else self.first + math.ceil(self.join[0] * self.fps - 1e-6)

    @property
    def b_whole(self) -> int:
        return self.first if self.join is None else self.first + math.ceil(self.join[1] * self.fps - 1e-6)

    def drawn(self, share: float = 1.0) -> int:
        """First frame in which the pen has passed this share of the curves."""
        if self.draw is None:
            return self.first
        at = self.draw[0] + share * (self.draw[1] - self.draw[0])
        return self.first + max(math.ceil(at * self.fps - 1e-6), 0)

    def share_of_b(self, frame: int) -> float:
        return 1.0 if self.join is None else law.part_done(self.seconds(frame), self.join)

    @property
    def frames(self) -> int:
        return self.last - self.first + 1

    def progress(self, frame: int) -> float:
        return (frame - self.first) / max(self.frames - 1, 1)

    def seconds(self, frame: int) -> float:
        return (frame - self.first) / self.fps


def x_units(px: float) -> float:
    return (px - CANVAS_W / 2) * PX


def z_units(py: float) -> float:
    return (CANVAS_H / 2 - py) * PX


class Stage:
    def __init__(self, *, width: int, height: int, fps: int, last_frame: int, fonts_dir: Path) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.items: list[Item] = []
        self.curves: list[Curve] = []
        self.fps = fps
        render = self.scene.render
        render.resolution_x, render.resolution_y, render.resolution_percentage = width, height, 100
        render.fps, render.fps_base = fps, 1.0
        self.scene.frame_start, self.scene.frame_end = 1, last_frame
        # Colours reach the file exactly as the style sheet names them.
        self.scene.display_settings.display_device = "sRGB"
        self.scene.view_settings.view_transform = "Standard"
        self.scene.view_settings.look = "None"
        self.regular = self._font(fonts_dir / style.FONT_REGULAR)
        self.bold = self._font(fonts_dir / style.FONT_BOLD)
        self.material = _flat_material()
        self.em = self._em_scale()
        self._camera()
        self._world()

    @staticmethod
    def _font(path: Path) -> bpy.types.VectorFont:
        if not path.is_file():
            raise SceneError("font_missing", f"font file {path} is not installed")
        return bpy.data.fonts.load(str(path), check_existing=True)

    def _em_scale(self) -> float:
        """Blender's font size is not the em of the typographer. Measured on a capital H, so sizes here are true."""
        data = bpy.data.curves.new("measure", "FONT")
        data.font, data.body, data.size = self.bold, "H", 1.0
        obj = bpy.data.objects.new("measure", data)
        self.scene.collection.objects.link(obj)
        bpy.context.view_layer.update()
        scale = style.CAP_HEIGHT_EM / obj.dimensions.y
        bpy.data.objects.remove(obj)
        bpy.data.curves.remove(data)
        return scale * PX

    def _camera(self) -> None:
        data = bpy.data.cameras.new("CAM_main")
        data.type, data.sensor_fit, data.ortho_scale = "ORTHO", "VERTICAL", CANVAS_H * PX
        camera = bpy.data.objects.new("CAM_main", data)
        camera.location, camera.rotation_euler = (0, -20, 0), (math.radians(90), 0, 0)
        self.scene.collection.objects.link(camera)
        self.scene.camera = camera

    def _world(self) -> None:
        world = bpy.data.worlds.new("ENV_world")
        background = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
        background.inputs["Color"].default_value = (*style.linear(style.BACKGROUND), 1.0)
        background.inputs["Strength"].default_value = 1.0
        self.scene.world = world

    # --- objects --------------------------------------------------------------------------------

    def segment(self, name: str, first: int, last: int, timing: dict[str, Any] | None = None) -> Segment:
        control = bpy.data.objects.new(f"CTRL_{name}", None)
        self.scene.collection.objects.link(control)
        times = {part: tuple(span) for part, span in (timing or {}).items() if span}
        return Segment(first, last, self.fps, control, timed=timing is not None, **times)

    def drive(self, segment: Segment, wt: Callable[[int], float], phi: Callable[[int], float]) -> None:
        """Key the control object on every frame. Everything that moves in the segment reads it."""
        segment.wt, segment.phi = wt, phi
        frames = range(segment.first, segment.last + 1)
        key(segment.control, "location", 0, [(f, wt(f)) for f in frames])
        key(segment.control, "location", 1, [(f, phi(f)) for f in frames])
        if segment.join:
            key(segment.control, "location", 2, [(f, segment.share_of_b(f)) for f in frames])
        if segment.draw:
            strokes = range(segment.first, segment.drawn() + 1)
            key(segment.control, "scale", 0, [(f, law.pen(segment.seconds(f), segment.draw)) for f in strokes])

    def add(
        self, name: str, data: Any, *, x: float, y: float, depth: float, color: str, first: int, last: int,
        alpha: float = 1.0, fade_in: bool = True, fade_out: bool = True,
    ) -> bpy.types.Object:  # fmt: skip
        """Place an object with its origin at pixel (x, y); smaller depth is nearer to the camera."""
        obj = bpy.data.objects.new(name, data)
        obj.location = (x_units(x), depth, z_units(y))
        self.scene.collection.objects.link(obj)
        obj.color = (*style.linear(color), alpha)
        self._show(obj, first, last, alpha, fade_in, fade_out)
        return obj

    def nodes(self, name: str, tree: bpy.types.NodeTree, **placement: Any) -> bpy.types.Object:
        obj = self.add(name, bpy.data.meshes.new(name), **placement)
        obj.modifiers.new("Nodes", "NODES").node_group = tree
        return obj

    def rectangle(self, name: str, *, width: float, height: float, **placement: Any) -> bpy.types.Object:
        """A filled rectangle in pixels, centred on its position."""
        return self.rectangles(name, [(0, 0, width, height)], **placement)

    def rectangles(
        self, name: str, parts: Iterable[tuple[float, float, float, float]], **placement: Any
    ) -> bpy.types.Object:
        """Many rectangles as one object: (x, y, width, height) of each in pixels, x and y from its position."""
        points, faces = [], []
        for x, y, width, height in parts:
            left, right, low, high = x - width / 2, x + width / 2, -y - height / 2, -y + height / 2
            faces.append(tuple(range(len(points), len(points) + 4)))
            points += [(left, 0, low), (right, 0, low), (right, 0, high), (left, 0, high)]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(x * PX, y, z * PX) for x, y, z in points], [], faces)
        mesh.materials.append(self.material)
        return self.add(name, mesh, **placement)

    def ring(self, name: str, *, radius: float, thickness: float, **placement: Any) -> bpy.types.Object:
        """A ring, or a disc when the thickness equals the radius."""
        n, outer, inner = 96, radius * PX, (radius - thickness) * PX
        circle = [(math.cos(math.tau * i / n), math.sin(math.tau * i / n)) for i in range(n)]
        mesh = bpy.data.meshes.new(name)
        if inner <= 0:
            mesh.from_pydata([(c * outer, 0, s * outer) for c, s in circle], [], [tuple(range(n))])
        else:
            points = [(c * r, 0, s * r) for r in (outer, inner) for c, s in circle]
            mesh.from_pydata(points, [], [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)])
        mesh.materials.append(self.material)
        return self.add(name, mesh, **placement)

    def text(
        self, name: str, body: str, *, size: float, x: float, y: float, color: str, first: int, last: int,
        bold: bool = False, align: str = "LEFT", max_width: float | None = None, max_lines: int = 1,
        fade_in: bool = True, fade_out: bool = True,
    ) -> bpy.types.Object:  # fmt: skip
        """A text whose first baseline sits at pixel y. Shrinks to fit, but never below the legible size."""
        data = bpy.data.curves.new(name, "FONT")
        data.font = self.bold if bold else self.regular
        data.align_x = align
        data.space_line = style.LINE_HEIGHT_EM * PX / self.em
        data.materials.append(self.material)
        obj = self.add(
            name, data, x=x, y=y, depth=-1.0, color=color, first=first, last=last, fade_in=fade_in, fade_out=fade_out
        )
        obj.rotation_euler.x = math.radians(90)
        limit = (max_width or style.SAFE_RIGHT_UPPER - x) * PX
        size = self._fit(obj, body, size, limit, max_lines)
        if align == "LEFT":
            obj.location.x -= min(_ink(obj)[0], 0.0)  # a "j" reaches to the left of its own start
        self.items.append(Item(obj, *self._solid(first, last, fade_in, fade_out), is_text=True, em_px=size))
        return obj

    def readout(self, name: str, tree: bpy.types.NodeTree, *, size: float, **placement: Any) -> bpy.types.Object:
        obj = self.nodes(name, tree, depth=-1.0, **placement)
        obj.rotation_euler.x = math.radians(90)
        solid = self._solid(placement["first"], placement["last"], True, True)
        self.items.append(Item(obj, *solid, is_text=True, em_px=size))
        return obj

    def _fit(self, obj: bpy.types.Object, body: str, size: float, limit: float, max_lines: int) -> float:
        while size >= style.MIN_TEXT_PX:
            obj.data.size = size * self.em
            lines = self._wrap(obj, body, limit)
            if lines is not None and len(lines) <= max_lines:
                obj.data.body = "\n".join(lines)
                return size
            size -= 2
        raise SceneError("text_too_long", f"{body!r} does not fit on {max_lines} line(s) at a legible size")

    @staticmethod
    def _wrap(obj: bpy.types.Object, body: str, limit: float) -> list[str] | None:
        def width(text: str) -> float:
            obj.data.body = text
            left, right = _ink(obj)
            return right - min(left, 0.0)  # from the start of the line, where the audit measures too

        lines: list[str] = []
        for word in _plain(body).split(" "):
            if lines and width(f"{lines[-1]} {word}") <= limit:
                lines[-1] += f" {word}"
            elif width(word) <= limit:
                lines.append(word)
            else:
                return None
        return lines

    # --- visibility -----------------------------------------------------------------------------

    def _fade_frames(self, first: int, last: int) -> int:
        return max(1, min(round(FADE_S * self.fps), (last - first) // 3))

    def _solid(self, first: int, last: int, fade_in: bool, fade_out: bool) -> tuple[int, int]:
        fade = self._fade_frames(first, last)
        return first + fade * fade_in, last - fade * fade_out

    def _show(self, obj, first: int, last: int, alpha: float, fade_in: bool, fade_out: bool) -> None:
        start, end = self._solid(first, last, fade_in, fade_out)
        points = [(first, 0.0), (start, alpha)] if fade_in else [(first, alpha)]
        points += [(end, alpha), (last, 0.0)] if fade_out else [(last, alpha)]
        key(obj, "color", 3, points)
        hidden = [(first, 0.0), (last + 1, 1.0)]
        key(obj, "hide_render", 0, ([(1, 1.0)] if first > 1 else []) + hidden, constant=True)


def _plain(body: str) -> str:
    """The font has one kind of hyphen and no narrow spaces; Blender would draw boxes for them. A number keeps its
    groups of three digits and a short unit on the same line, held by the no-break space, which the font has."""
    text = " ".join(body.split()).translate({0x2010: "-", 0x2011: "-"})
    return re.sub(r"(?<=\d) (?=\d{3}(?!\d)|[^\W\d]{1,3}\b|[\u00b0%])", "\u00a0", text)


def _ink(obj: bpy.types.Object) -> tuple[float, float]:
    """Left and right end of the drawn letters, seen from the start of the line."""
    bpy.context.view_layer.update()
    xs = [corner[0] for corner in obj.bound_box]
    return min(xs), max(xs)


def key(obj: bpy.types.ID, path: str, index: int, points: list[tuple[int, float]], *, constant: bool = False) -> None:
    """Write keys as they are: straight lines between them, or steps."""
    if obj.animation_data is None or obj.animation_data.action is None:
        obj.animation_data_create()
        obj.animation_data.action = bpy.data.actions.new(f"ACT_{obj.name}")
    curve = obj.animation_data.action.fcurve_ensure_for_datablock(obj, path, index=index)
    curve.keyframe_points.add(len(points))
    curve.keyframe_points.foreach_set("co", [value for point in points for value in point])
    kind = "CONSTANT" if constant else "LINEAR"
    for point in curve.keyframe_points:
        point.interpolation = kind
    curve.update()


def _flat_material() -> bpy.types.Material:
    """One material for everything: light of the object's own colour, as opaque as its alpha.

    Without lamps, shadows or bounces EEVEE on a GPU and Cycles on a CPU give the same picture.
    """
    material = bpy.data.materials.new("MTL_flat")
    material.surface_render_method = "BLENDED"
    tree = material.node_tree
    tree.nodes.clear()
    info = tree.nodes.new("ShaderNodeObjectInfo")
    emission = tree.nodes.new("ShaderNodeEmission")
    clear = tree.nodes.new("ShaderNodeBsdfTransparent")
    mix = tree.nodes.new("ShaderNodeMixShader")
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(info.outputs["Color"], emission.inputs["Color"])
    tree.links.new(info.outputs["Alpha"], mix.inputs[0])
    tree.links.new(clear.outputs[0], mix.inputs[1])
    tree.links.new(emission.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], output.inputs["Surface"])
    return material
