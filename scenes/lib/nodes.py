"""Geometry node trees for moving curves and live numbers.

The motion lives in the .blend itself: no Python handler is needed to play or re-render the file.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import bpy

Box = tuple[float, float, float, float]  # left, bottom, right, top, measured from the origin of the object


class Tree:
    """A small layer over the node API: call operations, get sockets back."""

    def __init__(self, name: str) -> None:
        self.group = bpy.data.node_groups.new(name, "GeometryNodeTree")
        self.group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def node(self, kind: str, **settings: Any) -> Any:
        node = self.group.nodes.new(kind)
        for key, value in settings.items():
            setattr(node, key, value)
        return node

    def feed(self, socket: Any, value: Any) -> None:
        if isinstance(value, bpy.types.NodeSocket):
            self.group.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, operation: str, *values: Any) -> Any:
        node = self.node("ShaderNodeMath", operation=operation)
        for socket, value in zip(node.inputs, values, strict=False):
            self.feed(socket, value)
        return node.outputs[0]

    def xyz(self, x: Any, y: Any, z: Any) -> Any:
        node = self.node("ShaderNodeCombineXYZ")
        for socket, value in zip(node.inputs, (x, y, z), strict=True):
            self.feed(socket, value)
        return node.outputs[0]

    def choose(self, condition: Any, if_true: Any, if_false: Any) -> Any:
        node = self.node("GeometryNodeSwitch", input_type="FLOAT")
        for socket, value in zip(node.inputs, (condition, if_false, if_true), strict=True):
            self.feed(socket, value)
        return node.outputs[0]

    def split(self, vector: Any) -> Any:
        node = self.node("ShaderNodeSeparateXYZ")
        self.feed(node.inputs[0], vector)
        return node.outputs

    def clock(self, control: bpy.types.Object) -> tuple[Any, Any, Any]:
        """(wt, phi) in radians and the share of wave B from the control object of the scene, the single source of
        time. The share is only set in a scene in which B comes in."""
        node = self.node("GeometryNodeObjectInfo", transform_space="ORIGINAL")
        node.inputs["Object"].default_value = control
        x, y, z = self.split(node.outputs["Location"])
        return x, y, z

    def pen(self, control: bpy.types.Object, width: float) -> Any:
        """The place up to which the curves are drawn, in a scene that draws them."""
        node = self.node("GeometryNodeObjectInfo", transform_space="ORIGINAL")
        node.inputs["Object"].default_value = control
        share, _, _ = self.split(node.outputs["Scale"])
        return self.math("MULTIPLY", self.math("SUBTRACT", share, 0.5), width)

    def grid(self, width: float, columns: int, height: float = 1.0, rows: int = 2) -> tuple[Any, Any, Any]:
        """A sheet of quads. Returns the mesh, x along it, and v across it: -0.5 or +0.5 for a strip."""
        node = self.node("GeometryNodeMeshGrid")
        self.feed(node.inputs["Size X"], width)
        self.feed(node.inputs["Size Y"], height)
        self.feed(node.inputs["Vertices X"], columns)
        self.feed(node.inputs["Vertices Y"], rows)
        x, v, _ = self.split(self.node("GeometryNodeInputPosition").outputs[0])
        return node.outputs["Mesh"], x, v

    def place(self, geometry: Any, position: Any) -> Any:
        node = self.node("GeometryNodeSetPosition")
        self.feed(node.inputs["Geometry"], geometry)
        self.feed(node.inputs["Position"], position)
        return node.outputs[0]

    def finish(self, geometry: Any, material: bpy.types.Material) -> bpy.types.NodeTree:
        paint = self.node("GeometryNodeSetMaterial")
        self.feed(paint.inputs["Geometry"], geometry)
        paint.inputs["Material"].default_value = material
        output = self.node("NodeGroupOutput")
        self.feed(output.inputs[0], paint.outputs[0])
        return self.group

    def wave(
        self, x: Any, control: bpy.types.Object, a: float, b: float, k: float, joins: bool = False
    ) -> tuple[Any, Any]:
        """Height and slope of a sin(kx - wt) + b sin(kx - wt + phi), as in law.superposition. With `joins` b is
        multiplied with the share of wave B."""
        wt, phi, share = self.clock(control)
        theta = self.math("SUBTRACT", self.math("MULTIPLY", x, k), wt)
        shifted = self.math("ADD", theta, phi)

        def total(function: str, scale: float) -> Any:
            first = self.math("MULTIPLY", self.math(function, theta), a * scale)
            strength = self.math("MULTIPLY", share, b * scale) if joins else b * scale
            second = self.math("MULTIPLY", self.math(function, shifted), strength)
            return self.math("ADD", first, second)

        return total("SINE", 1.0), total("COSINE", k)


def ribbon(
    name: str, control, material, *, width: float, a: float, b: float, k: float, thickness: float, joins: bool = False,
    draws: bool = False,
):  # fmt: skip
    """The curve as a flat band of constant thickness, measured across the curve."""
    tree = Tree(name)
    mesh, x, v = tree.grid(width, RIBBON_COLUMNS)
    if draws:  # what is not drawn yet waits at the pen, without any area
        x = tree.math("MINIMUM", x, tree.pen(control, width))
    height, slope = tree.wave(x, control, a, b, k, joins)
    length = tree.math("SQRT", tree.math("ADD", tree.math("MULTIPLY", slope, slope), 1.0))
    offset = tree.math("DIVIDE", tree.math("MULTIPLY", v, thickness), length)
    shift_x = tree.math("MULTIPLY", tree.math("MULTIPLY", offset, slope), -1.0)
    return tree.finish(
        tree.place(mesh, tree.xyz(tree.math("ADD", x, shift_x), 0.0, tree.math("ADD", height, offset))), material
    )


def hatching(
    name: str, control, material, *, width: float, a: float, b: float, k: float, pitch: float, thickness: float,
    slant: int, clear: Iterable[Box] = (), joins: bool = False, draws: bool = False,
):  # fmt: skip
    """Lines at 45 degrees between the curve and its axis. They stand still: the curve covers and uncovers them.

    A line meets the axis at x = foot and rises (slant 1) or falls (slant -1) to the right. It is made of short pieces:
    those outside the area are dropped, those that cross the curve end there. The boxes in `clear` stay empty.
    """
    tree = Tree(name)
    reach = a + b  # no wave gets higher
    spacing = pitch * math.sqrt(2)  # along the axis
    half = math.ceil((width / 2 + reach) / spacing)
    pieces = 2 * math.ceil(reach * k / math.tau * PIECES_PER_WAVE)  # an even number puts a joint on the axis
    # Every piece is a quad with four corners of its own, cut out of a sheet of numbered points. A quad, asked for its
    # position, gives the middle of its corners; with the added 0.25 all of them round down to the same piece.
    columns, rows = 2 * (2 * half + 1), 2 * pieces
    mesh, x, y = tree.grid(columns - 1, columns, rows - 1, rows)
    column, row = tree.math("ADD", x, (columns - 1) / 2 + 0.25), tree.math("ADD", y, (rows - 1) / 2 + 0.25)
    line, piece = (tree.math("FLOOR", tree.math("DIVIDE", value, 2)) for value in (column, row))
    column_rest, row_rest = (tree.math("FLOORED_MODULO", value, 2) for value in (column, row))
    foot = tree.math("MULTIPLY", tree.math("SUBTRACT", line, half), spacing)
    above = tree.math("SIGN", tree.math("SUBTRACT", piece, pieces / 2 - 0.5))

    def joint(number: Any) -> Any:
        return tree.math("MULTIPLY", tree.math("SUBTRACT", number, pieces / 2), 2 * reach / pieces)

    def along(z: Any) -> Any:
        return tree.math("ADD", foot, tree.math("MULTIPLY", z, slant))

    def room(z: Any) -> tuple[Any, Any]:
        """Distance from the line to the curve, seen from the axis and negative beyond the curve, and its slope."""
        height, slope = tree.wave(along(z), control, a, b, k, joins)
        change = tree.math("SUBTRACT", tree.math("MULTIPLY", slope, slant), 1.0)
        return tree.math("MULTIPLY", tree.math("SUBTRACT", height, z), above), tree.math("MULTIPLY", change, above)

    low, high = joint(piece), joint(tree.math("ADD", piece, 1.0))
    (low_room, _), (high_room, _) = room(low), room(high)
    drop = tree.math("LESS_THAN", tree.math("MAXIMUM", low_room, high_room), 0.0)
    # The crossing: a straight line between both ends finds it nearly, one step of Newton's method exactly. Only where
    # the line just touches the curve does that step jump away; the first guess, less than 0.4 px off, is better there.
    share = tree.math("DIVIDE", low_room, tree.math("SUBTRACT", low_room, high_room))
    guess = tree.math("ADD", low, tree.math("MULTIPLY", tree.math("SUBTRACT", high, low), share))
    guess_room, change = room(guess)
    step = tree.math("SUBTRACT", guess, tree.math("DIVIDE", guess_room, change))
    step = tree.math("MINIMUM", tree.math("MAXIMUM", step, low), high)
    nearer = tree.math("LESS_THAN", tree.math("ABSOLUTE", room(step)[0]), tree.math("ABSOLUTE", guess_room))
    crossing = tree.choose(nearer, step, guess)
    low, high = (
        tree.choose(tree.math("LESS_THAN", distance, 0.0), crossing, z)
        for z, distance in ((low, low_room), (high, high_room))
    )

    for left, bottom, right, top in clear:
        sides = [tree.math("MULTIPLY", tree.math("SUBTRACT", side, foot), slant) for side in (left, right)]
        enter = tree.math("MAXIMUM", tree.math("MINIMUM", *sides), bottom)
        leave = tree.math("MINIMUM", tree.math("MAXIMUM", *sides), top)
        touched = tree.math("LESS_THAN", tree.math("MAXIMUM", low, enter), tree.math("MINIMUM", high, leave))
        starts_free, ends_free = tree.math("LESS_THAN", low, enter), tree.math("GREATER_THAN", high, leave)
        cut_end, cut_start = (tree.math("MULTIPLY", touched, free) for free in (starts_free, ends_free))
        # Free at both ends or at neither: the piece goes. Free at one end: that end stays.
        both = tree.math("COMPARE", starts_free, ends_free, 0.5)
        drop = tree.math("MAXIMUM", drop, tree.math("MULTIPLY", touched, both))
        low, high = tree.choose(cut_start, leave, low), tree.choose(cut_end, enter, high)

    if draws:
        drop = tree.math("MAXIMUM", drop, tree.math("GREATER_THAN", along(low), tree.pen(control, width)))
    for rest in (column_rest, row_rest):  # the quads between two lines or two pieces
        drop = tree.math("MAXIMUM", drop, tree.math("GREATER_THAN", rest, 1.5))
    delete = tree.node("GeometryNodeDeleteGeometry", domain="FACE")
    tree.feed(delete.inputs["Geometry"], mesh)
    tree.feed(delete.inputs["Selection"], drop)
    z = tree.choose(tree.math("GREATER_THAN", row_rest, 1.0), high, low)
    side = tree.math("SUBTRACT", tree.math("GREATER_THAN", column_rest, 1.0), 0.5)
    across = tree.math("MULTIPLY", side, thickness / math.sqrt(2))
    corner = tree.xyz(
        tree.math("ADD", along(z), across), 0.0, tree.math("SUBTRACT", z, tree.math("MULTIPLY", across, slant))
    )
    return tree.finish(tree.place(delete.outputs[0], corner), material)


def rider(name: str, control, material, *, x: float, a: float, b: float, k: float, radius: float, joins: bool = False):
    """A dot that stays at one place and moves up and down with the curve."""
    tree = Tree(name)
    circle = tree.node("GeometryNodeMeshCircle", fill_type="NGON")
    tree.feed(circle.inputs["Vertices"], 48)
    tree.feed(circle.inputs["Radius"], radius)
    height, _ = tree.wave(x, control, a, b, k, joins)
    px, py, _ = tree.split(tree.node("GeometryNodeInputPosition").outputs[0])
    return tree.finish(
        tree.place(circle.outputs["Mesh"], tree.xyz(tree.math("ADD", px, x), 0.0, tree.math("ADD", py, height))),
        material,
    )


def _number(tree: Tree, value: Any, decimals: int, before: str, after: str, size: float, font) -> Any:
    text = tree.node("FunctionNodeValueToString")
    tree.feed(text.inputs["Value"], value)
    tree.feed(text.inputs["Decimals"], decimals)
    join = tree.node("GeometryNodeStringJoin")
    # A multi-input socket lists its links newest first.
    for part in (after, text.outputs[0], before):
        if isinstance(part, str):
            constant = tree.node("FunctionNodeInputString", string=part)
            part = constant.outputs[0]
        tree.group.links.new(part, join.inputs["Strings"])
    curves = tree.node("GeometryNodeStringToCurves")
    tree.feed(curves.inputs["String"], join.outputs[0])
    tree.feed(curves.inputs["Size"], size)
    curves.inputs["Font"].default_value = font
    fill = tree.node("GeometryNodeFillCurve")
    tree.feed(fill.inputs["Curve"], curves.outputs["Curve Instances"])
    realize = tree.node("GeometryNodeRealizeInstances")
    tree.feed(realize.inputs["Geometry"], fill.outputs[0])
    return realize.outputs[0]


def phase_readout(name: str, control, material, *, size: float, font, before: str = "", after: str = "°"):
    tree = Tree(name)
    _, phi, _ = tree.clock(control)
    # Rounded here, and zero added, because -0.4 would otherwise be written as "-0".
    degrees = tree.math("ADD", tree.math("ROUND", tree.math("DEGREES", phi)), 0.0)
    return tree.finish(_number(tree, degrees, 0, before, after, size, font), material)


def amplitude_readout(
    name: str, control, material, *, a: float, b: float, size: float, font, before: str = "", joins: bool = False
):
    """sqrt(a^2 + b^2 + 2ab cos phi), as in law.resultant_amplitude."""
    tree = Tree(name)
    _, phi, share = tree.clock(control)
    if joins:
        b_now = tree.math("MULTIPLY", share, b)
        both = tree.math("MULTIPLY", tree.math("COSINE", phi), tree.math("MULTIPLY", b_now, 2 * a))
        square = tree.math("ADD", both, tree.math("ADD", tree.math("MULTIPLY", b_now, b_now), a * a))
    else:
        square = tree.math("ADD", tree.math("MULTIPLY", tree.math("COSINE", phi), 2 * a * b), a * a + b * b)
    amplitude = tree.math("SQRT", tree.math("MAXIMUM", square, 0.0))
    return tree.finish(_number(tree, amplitude, 2, before, "", size, font), material)


RIBBON_COLUMNS = 513
PIECES_PER_WAVE = 32  # of a hatching line, per wavelength
