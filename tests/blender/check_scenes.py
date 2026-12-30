"""Checks of the scene code that need a real Blender; the image is enough, no pytest and no graphics card.

    docker run --rm -v "$PWD:/repo:ro" blender-render-worker:dev \
        blender --background --factory-startup --python-exit-code 3 --python /repo/tests/blender/check_scenes.py

Every check of scenes/lib/audit.py has to catch the fault it exists for.
"""

import copy
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scenes"), str(ROOT / "worker")]

import bpy

import render
from lib import audit, nodes, style
from lib.stage import SceneError, key
from templates import common, takeaway, wave_pair

FONTS = "/opt/render-worker/fonts"
PLAN = {
    "width": 270, "height": 480, "fps": 24, "seed": 0, "fonts_dir": FONTS,
    "scenes": [
        {"template": "wave_pair", "first": 1, "last": 24, "params": {"headline": "Two identical waves"}},
        {"template": "resultant_wave", "first": 25, "last": 72, "params": {"headline": "Now add them together"}},
        {"template": "takeaway", "first": 73, "last": 96,
         "params": {"headline": "Cancellation needs", "points": ["Same frequency", "Equal amplitude"], "caveat": "Here."}},
    ],
}  # fmt: skip
WAVES = {
    "amplitude_a": 1.0, "amplitude_b": 0.8, "cycles_visible": 2.0, "cycles_per_second": 0.4,
    "phase_start_deg": 0.0, "phase_end_deg": 180.0,
}  # fmt: skip
for _scene in PLAN["scenes"][:2]:
    _scene["params"] |= WAVES


def fresh(plan=PLAN):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return render.build(plan)


def expect(code, action):
    try:
        action()
    except SceneError as error:
        assert error.code == code, f"expected {code}, got {error.code}: {error}"
    else:
        raise AssertionError(f"{code} was not noticed")


def text(stage, number=0):
    return [item for item in stage.items if item.is_text][number]


def good_scene_passes():
    report = audit.run(fresh())
    assert len(report["curves"]) == 5, report["curves"]
    assert max(c["max_error_px"] for c in report["curves"]) < 0.05
    assert len(report["hatching"]) == 4, report["hatching"]  # A and B in two scenes; the sum is only a line
    assert max(h["max_error_px"] for h in report["hatching"]) < 0.05


def wrong_amplitude():
    stage = fresh()
    stage.curves[-1].b *= 0.95
    expect("physics_mismatch", lambda: audit.run(stage))


def curve_that_ignores_the_phase():
    stage = fresh()
    curve = stage.curves[-1]
    curve.segment.phi = lambda _frame: 0.0
    expect("physics_mismatch", lambda: audit.run(stage))


def hatched(stage, name):
    return next(c for c in stage.curves if c.hatching and c.hatching.name.startswith(f"HATCH_{name}"))


def hatching_is_missing():
    stage = fresh()
    hatched(stage, "A").hatching.modifiers.clear()
    expect("geometry_missing", lambda: audit.run(stage))


def hatching_slides_over_the_paper():
    stage = fresh()
    curve = hatched(stage, "A")
    key(curve.hatching, "location", 0, [(curve.segment.first, 0.0), (curve.segment.last, 0.3)])
    expect("physics_mismatch", lambda: audit.run(stage))


def hatching_crosses_its_curve():
    stage = fresh()
    curve = hatched(stage, "B")
    pitch, thickness = style.HATCH_PITCH_PX * style.PX, style.HATCH_PX * style.PX
    curve.hatching.modifiers["Nodes"].node_group = nodes.hatching(
        "NG_wrong", curve.segment.control, stage.material, width=common.DRAWN_WIDTH, a=curve.a, b=1.05 * curve.b,
        k=curve.k, pitch=pitch, thickness=thickness, slant=curve.slant,
    )  # fmt: skip
    expect("physics_mismatch", lambda: audit.run(stage))


def hatching_leans_the_wrong_way():
    stage = fresh()
    a, b = hatched(stage, "A"), hatched(stage, "B")
    a.hatching.modifiers["Nodes"].node_group = b.hatching.modifiers["Nodes"].node_group
    a.hatching.location, a.obj.location = b.hatching.location, b.obj.location
    a.a, a.b = b.a, b.b
    a.obj.modifiers["Nodes"].node_group = b.obj.modifiers["Nodes"].node_group
    expect("physics_mismatch", lambda: audit.run(stage))


def hatching_tells_a_from_b():
    """Seen in the drawn lines, frame after frame: A rises to the right, B falls, and no line leaves its place."""
    stage = fresh()
    for name, slant in (("A", 1), ("B", -1)):
        curve, feet = hatched(stage, name), []
        for frame in (10, 11):
            stage.scene.frame_set(frame)
            pieces = [(low, high) for low, high in audit._pieces(curve) if high[1] - low[1] > 1]
            assert len(pieces) > 100
            assert all(abs((high[0] - low[0]) / (high[1] - low[1]) - slant) < 0.01 for low, high in pieces)
            feet.append({round(low[0] - slant * low[1]) for low, _ in pieces})
        # The wave uncovers a new line now and then. All others are where they were.
        assert len(feet[0] & feet[1]) >= 0.9 * max(map(len, feet)), "the hatching moved between two frames"


def hatching_leaves_a_text_free():
    stage = fresh()
    curve = hatched(stage, "A")
    stage.text("TXT_note", "On the area", size=52, x=300, y=650, color=style.TEXT, first=1, last=24)
    expect("text_overlap", lambda: audit.run(stage))
    stage.curves.remove(curve)
    common.curve(
        stage, curve.segment, "again", y=wave_pair.ROW_A, a=1.0, b=0.0, k=curve.k, unit_px=wave_pair.UNIT_PX,
        color=style.WAVE_A, slant=style.RISING,
    )  # fmt: skip
    audit.run(stage)


def hatching_holds_for_every_wave_a_brief_can_ask_for():
    plan = copy.deepcopy(PLAN)
    plan["scenes"] = []
    for i, (a, b, cycles) in enumerate(((0.1, 1.0, 1.0), (1.0, 1.0, 4.0), (0.7, 0.1, 3.63), (0.4, 0.9, 1.5))):
        params = WAVES | {"amplitude_a": a, "amplitude_b": b, "cycles_visible": cycles, "phase_end_deg": -360.0}
        template = ("wave_pair", "resultant_wave")[i % 2]
        params["headline"] = "Waves"
        plan["scenes"].append({"template": template, "first": 48 * i + 1, "last": 48 * i + 48, "params": params})
    report = audit.run(fresh(plan))
    assert len(report["hatching"]) == 8
    assert max(h["max_error_px"] for h in report["hatching"]) < 0.4, report["hatching"]


def text_outside():
    stage = fresh()
    text(stage).obj.location.x += 6
    expect("outside_safe_area", lambda: audit.run(stage))


def text_on_text():
    stage = fresh()
    a, b = text(stage, 0), text(stage, 1)
    b.obj.location = a.obj.location
    expect("text_overlap", lambda: audit.run(stage))


def tiny_text():
    stage = fresh()
    text(stage).em_px = 20
    expect("text_too_small", lambda: audit.run(stage))


def ordinary_texts_fit():
    """Texts that were once accepted by the fitting and then refused by the audit."""
    for headline, points, caveat in (
        ("Noise cancelling headphones explained", ["The sum stays flat"], "Here."),
        ("jump in the wave", ["Same", "Equal", "Opposite", "The sum stays flat"], "Here."),
        ("\u00dcberlagerung von Wellen", ["Microphone near the ear"], "Here."),
        ("\u00c5ngstr\u00f6m", ["A", "B", "C", "Microphone near the ear"],
         "The energy does not vanish: it goes to other places."),
    ):  # fmt: skip
        plan = copy.deepcopy(PLAN)
        for scene in plan["scenes"]:
            scene["params"]["headline"] = headline
        plan["scenes"][2]["params"] |= {"points": points, "caveat": caveat}
        audit.run(fresh(plan))


def room_for_a_point_is_what_the_worker_checks():
    """POINT_WIDTH_PX in worker/app/worker.py, which cannot be imported here."""
    source = (ROOT / "worker/app/worker.py").read_text(encoding="utf-8")
    assert (
        f"POINT_WIDTH_PX, POINT_MIN_EM_PX = {style.SAFE_RIGHT_LOWER - takeaway.TEXT_X}, {style.MIN_TEXT_PX}" in source
    )


def text_that_cannot_fit():
    plan = copy.deepcopy(PLAN)
    plan["scenes"][0]["params"]["headline"] = "W" * 40
    expect("text_too_long", lambda: fresh(plan))


def no_graphics_card():
    stage = fresh()
    expect("gpu_unavailable", lambda: render.configure(stage, "gpu", 0))


def pixels(path):
    image = bpy.data.images.load(str(path))
    try:
        return list(image.pixels)
    finally:
        bpy.data.images.remove(image)


def picture(folder, device, frame=60):
    stage = fresh()
    render.configure(stage, device, 0)
    done = render.render(stage, folder, frame, frame)
    assert done["rendered"] == 1
    return folder / f"frame_{frame:05d}.png"


def both_engines_draw_the_same():
    """EEVEE for the graphics card, here on Mesa's software renderer, against Cycles for the processor."""
    render.gpu_renderer = lambda: "software, for this test only"
    with tempfile.TemporaryDirectory() as folder:
        a, b = (pixels(picture(Path(folder) / device, device)) for device in ("cpu", "gpu"))
    differences = [abs(x - y) for x, y in zip(a, b, strict=True)]
    mean = sum(differences) / len(differences)
    far = sum(d > 0.25 for d in differences) / len(differences)
    print(f"mean difference {mean:.4f}, share of clearly different values {far:.4f}")
    assert mean < 0.01, mean  # edges are smoothed a little differently
    assert far < 0.01, far


def finished_frames_are_kept_and_broken_ones_redone():
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        stage = fresh()
        render.configure(stage, "cpu", 0)
        assert render.render(stage, folder, 58, 60)["rendered"] == 3
        before = (folder / "frame_00058.png").read_bytes()
        (folder / "frame_00059.png").write_bytes(before[: len(before) // 2])
        assert render.render(stage, folder, 58, 60)["rendered"] == 1
        assert (folder / "frame_00058.png").read_bytes() == before
        assert render.is_complete(folder / "frame_00059.png")


def empty_picture_is_noticed():
    with tempfile.TemporaryDirectory() as name:
        path = Path(name) / "black.png"
        image = bpy.data.images.new("black", 8, 8)
        image.filepath_raw, image.file_format = str(path), "PNG"
        image.save()
        expect("render_failed", lambda: render.check_backdrop(path, 1))


CHECKS = [
    good_scene_passes, wrong_amplitude, curve_that_ignores_the_phase, hatching_is_missing, hatching_slides_over_the_paper,
    hatching_crosses_its_curve, hatching_leans_the_wrong_way, hatching_tells_a_from_b, hatching_leaves_a_text_free,
    hatching_holds_for_every_wave_a_brief_can_ask_for, text_outside, text_on_text, tiny_text,
    text_that_cannot_fit, ordinary_texts_fit, room_for_a_point_is_what_the_worker_checks, no_graphics_card, finished_frames_are_kept_and_broken_ones_redone, empty_picture_is_noticed,
    both_engines_draw_the_same,
]  # fmt: skip

failed = {}
for check in CHECKS:
    began = time.monotonic()
    try:
        check()
        result = "ok"
    except Exception as error:
        failed[check.__name__] = result = f"FAILED {type(error).__name__}: {error}"
    print(f"CHECK {check.__name__}: {result} ({time.monotonic() - began:.1f} s)", flush=True)
print("RESULT", json.dumps({"checks": len(CHECKS), "failed": failed}), flush=True)
sys.exit(1 if failed else 0)
