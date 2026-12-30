"""Geometry node trees for moving curves and live numbers.

The motion lives in the .blend itself: no Python handler is needed to play or re-render the file.
"""

from __future__ import annotations

from typing import Any

import bpy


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

    def split(self, vector: Any) -> Any:
        node = self.node("ShaderNodeSeparateXYZ")
        self.feed(node.inputs[0], vector)
        return node.outputs

    def clock(self, control: bpy.types.Object) -> tuple[Any, Any]:
        """(wt, phi) in radians from the control object of the scene, the single source of time."""
        node = self.node("GeometryNodeObjectInfo", transform_space="ORIGINAL")
        node.inputs["Object"].default_value = control
        x, y, _ = self.split(node.outputs["Location"])
        return x, y

    def grid(self, width: float, columns: int) -> tuple[Any, Any, Any]:
        """A strip of quads. Returns the mesh, x along it, and v = -0.5 or +0.5 across it."""
        node = self.node("GeometryNodeMeshGrid")
        self.feed(node.inputs["Size X"], width)
        self.feed(node.inputs["Size Y"], 1.0)
        self.feed(node.inputs["Vertices X"], columns)
        self.feed(node.inputs["Vertices Y"], 2)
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

    def wave(self, x: Any, control: bpy.types.Object, a: float, b: float, k: float) -> tuple[Any, Any]:
        """Height and slope of a sin(kx - wt) + b sin(kx - wt + phi), as in law.superposition."""
        wt, phi = self.clock(control)
        theta = self.math("SUBTRACT", self.math("MULTIPLY", x, k), wt)
        shifted = self.math("ADD", theta, phi)

        def total(function: str, scale: float) -> Any:
            first = self.math("MULTIPLY", self.math(function, theta), a * scale)
            second = self.math("MULTIPLY", self.math(function, shifted), b * scale)
            return self.math("ADD", first, second)

        return total("SINE", 1.0), total("COSINE", k)


def ribbon(name: str, control, material, *, width: float, a: float, b: float, k: float, thickness: float):
    """The curve as a flat band of constant thickness, measured across the curve."""
    tree = Tree(name)
    mesh, x, v = tree.grid(width, RIBBON_COLUMNS)
    height, slope = tree.wave(x, control, a, b, k)
    length = tree.math("SQRT", tree.math("ADD", tree.math("MULTIPLY", slope, slope), 1.0))
    offset = tree.math("DIVIDE", tree.math("MULTIPLY", v, thickness), length)
    shift_x = tree.math("MULTIPLY", tree.math("MULTIPLY", offset, slope), -1.0)
    return tree.finish(
        tree.place(mesh, tree.xyz(tree.math("ADD", x, shift_x), 0.0, tree.math("ADD", height, offset))), material
    )


def area(name: str, control, material, *, width: float, a: float, b: float, k: float):
    """The surface between the curve and its axis."""
    tree = Tree(name)
    mesh, x, v = tree.grid(width, RIBBON_COLUMNS)
    height, _ = tree.wave(x, control, a, b, k)
    share = tree.math("ADD", v, 0.5)
    return tree.finish(tree.place(mesh, tree.xyz(x, 0.0, tree.math("MULTIPLY", height, share))), material)


def rider(name: str, control, material, *, x: float, a: float, b: float, k: float, radius: float):
    """A dot that stays at one place and moves up and down with the curve."""
    tree = Tree(name)
    circle = tree.node("GeometryNodeMeshCircle", fill_type="NGON")
    tree.feed(circle.inputs["Vertices"], 48)
    tree.feed(circle.inputs["Radius"], radius)
    height, _ = tree.wave(x, control, a, b, k)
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
    _, phi = tree.clock(control)
    # Rounded here, and zero added, because -0.4 would otherwise be written as "-0".
    degrees = tree.math("ADD", tree.math("ROUND", tree.math("DEGREES", phi)), 0.0)
    return tree.finish(_number(tree, degrees, 0, before, after, size, font), material)


def amplitude_readout(name: str, control, material, *, a: float, b: float, size: float, font, before: str = ""):
    """sqrt(a^2 + b^2 + 2ab cos phi), as in law.resultant_amplitude."""
    tree = Tree(name)
    _, phi = tree.clock(control)
    square = tree.math("ADD", tree.math("MULTIPLY", tree.math("COSINE", phi), 2 * a * b), a * a + b * b)
    amplitude = tree.math("SQRT", tree.math("MAXIMUM", square, 0.0))
    return tree.finish(_number(tree, amplitude, 2, before, "", size, font), material)


RIBBON_COLUMNS = 513
