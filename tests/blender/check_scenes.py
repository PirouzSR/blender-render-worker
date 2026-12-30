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
from lib import audit, style
from lib.stage import SceneError
from templates import takeaway

FONTS = "/usr/share/fonts/opentype/inter"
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


def wrong_amplitude():
    stage = fresh()
    stage.curves[-1].b *= 0.95
    expect("physics_mismatch", lambda: audit.run(stage))


def curve_that_ignores_the_phase():
    stage = fresh()
    curve = stage.curves[-1]
    curve.segment.phi = lambda _frame: 0.0
    expect("physics_mismatch", lambda: audit.run(stage))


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
    good_scene_passes, wrong_amplitude, curve_that_ignores_the_phase, text_outside, text_on_text, tiny_text,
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
