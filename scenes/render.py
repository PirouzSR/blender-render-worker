"""Entry point inside Blender. The worker starts it; nothing from a brief is ever executed.

    blender --background --factory-startup --offline-mode --disable-autoexec --python-exit-code 3 \
        --python scenes/render.py -- --plan plan.json --out DIR --device cpu

Talks to the worker over stdout: lines starting with MW_ carry one JSON object each.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy

from lib import audit, style
from lib.stage import SceneError, Stage
from templates import TEMPLATES

EEVEE_SAMPLES = 16
CYCLES_SAMPLES, CYCLES_MIN_SAMPLES = 32, 8  # flat areas stop at the minimum
PNG_END = b"IEND\xaeB`\x82"
COLOR_TOLERANCE = 2 / 255


def say(kind: str, **data: object) -> None:
    print(f"MW_{kind} {json.dumps(data)}", flush=True)


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="render.py")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="folder for the frames")
    parser.add_argument("--device", choices=("gpu", "cpu"), required=True)
    parser.add_argument("--blend", type=Path)
    parser.add_argument("--layout", type=Path)
    parser.add_argument("--frames", help="FIRST-LAST, default all")
    parser.add_argument("--check-only", action="store_true", help="build and audit, render nothing")
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])


def build(plan: dict) -> Stage:
    stage = Stage(
        width=plan["width"], height=plan["height"], fps=plan["fps"], last_frame=plan["scenes"][-1]["last"],
        fonts_dir=Path(plan["fonts_dir"]),
    )  # fmt: skip
    backdrop(stage)
    for number, scene in enumerate(plan["scenes"], 1):
        segment = stage.segment(f"{number:02}_{scene['template']}", scene["first"], scene["last"], scene.get("timing"))
        TEMPLATES[scene["template"]](stage, segment, scene["params"])
    return stage


def backdrop(stage: Stage) -> None:
    """Squared paper with a margin. The lowest left corner stays bare paper, check_backdrop() looks there."""
    w, h, pitch = style.CANVAS_W, style.CANVAS_H, 36
    across = [(x, 1.6) for x in range(pitch, w, pitch)] + [(72, 4)]
    down = [(y, 1.6) for y in range(12, h - 20, pitch)] + [(228, 4)]
    stage.rectangles(
        "GRID", [(x - w / 2, 0, thick, h) for x, thick in across] + [(0, y - h / 2, w, thick) for y, thick in down],
        x=w / 2, y=h / 2, depth=2.0, color=style.GRID, first=1, last=stage.scene.frame_end, fade_in=False, fade_out=False,
    )  # fmt: skip


def configure(stage: Stage, device: str, seed: int) -> str:
    """Set up the engine and return the name of what really draws."""
    scene = stage.scene
    image = scene.render.image_settings
    image.media_type = "IMAGE"
    image.file_format, image.color_mode, image.color_depth, image.compression = "PNG", "RGB", "8", 30
    scene.render.use_motion_blur = False
    scene.render.dither_intensity = 0.0
    if device == "cpu":
        scene.render.engine = "CYCLES"
        cycles = scene.cycles
        cycles.device, cycles.samples, cycles.seed = "CPU", CYCLES_SAMPLES, seed
        cycles.use_adaptive_sampling, cycles.use_denoising = True, False
        cycles.adaptive_threshold, cycles.adaptive_min_samples = 0.01, CYCLES_MIN_SAMPLES
        cycles.max_bounces, cycles.transparent_max_bounces = 0, 16
        scene.render.use_persistent_data = True
        return f"Cycles on {scene.render.threads} CPU threads"
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = EEVEE_SAMPLES
    # Nothing here casts a shadow; the default would still reserve 512 MB of the card for them.
    scene.eevee.use_shadows, scene.eevee.shadow_pool_size = False, "16"
    return gpu_renderer()


def gpu_renderer() -> str:
    """Name of the graphics card, or a SceneError when Blender would draw without one."""
    import gpu

    try:
        ctypes.CDLL("libEGL_nvidia.so.0")  # without it Blender dies instead of explaining itself
        gpu.init()
        kind = gpu.platform.device_type_get()
        name = f"{gpu.platform.renderer_get()} ({gpu.platform.version_get()})"
    except (OSError, SystemError, RuntimeError) as error:
        raise SceneError("gpu_unavailable", f"no NVIDIA graphics in this container: {error}") from error
    if kind != "NVIDIA":
        raise SceneError("gpu_unavailable", f"expected an NVIDIA card, Blender sees {kind}: {name}")
    return name


def check_backdrop(path: Path, frame: int) -> None:
    """The lowest left corner always shows the bare backdrop in its exact colour.

    Blender 5.2 can write an empty picture on NVIDIA cards without any error (its issue 168596).
    """
    image = bpy.data.images.load(str(path))
    try:
        corner = image.pixels[:3]
    finally:
        bpy.data.images.remove(image)
    wanted = [int(style.BACKGROUND[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    if any(abs(a - b) > COLOR_TOLERANCE for a, b in zip(corner, wanted, strict=True)):
        raise SceneError("render_failed", f"frame {frame} came out empty or in wrong colours")


def is_complete(path: Path) -> bool:
    """A frame from an earlier run counts only when the file was written to its end."""
    try:
        with path.open("rb") as handle:
            handle.seek(-len(PNG_END), os.SEEK_END)
            return handle.read() == PNG_END
    except OSError:
        return False


def render(stage: Stage, out: Path, first: int, last: int) -> dict[str, float | int]:
    out.mkdir(parents=True, exist_ok=True)
    total, new, spent = last - first + 1, 0, 0.0
    partial = out / "partial.png"
    for done, frame in enumerate(range(first, last + 1), 1):
        target = out / f"frame_{frame:05d}.png"
        if not is_complete(target):
            began = time.monotonic()
            partial.unlink(missing_ok=True)
            stage.scene.frame_set(frame)
            stage.scene.render.filepath = str(partial)
            bpy.ops.render.render(write_still=True)
            if not is_complete(partial):
                raise SceneError("render_failed", f"Blender wrote no picture for frame {frame}")
            check_backdrop(partial, frame)
            partial.replace(target)
            new, spent = new + 1, spent + time.monotonic() - began
        say("PROGRESS", done=done, total=total)
    return {"rendered": new, "seconds": round(spent, 2)}


def main() -> None:
    options = arguments()
    plan = json.loads(options.plan.read_text(encoding="utf-8"))
    stage = build(plan)
    layout = audit.run(stage)
    if options.layout:
        options.layout.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    engine = "CYCLES" if options.device == "cpu" else "BLENDER_EEVEE"
    renderer = "none" if options.check_only else configure(stage, options.device, plan["seed"])
    if options.blend:
        stage.scene.frame_set(1)
        bpy.ops.wm.save_as_mainfile(filepath=str(options.blend), compress=True)
    say("START", engine=engine, renderer=renderer, blender_version=bpy.app.version_string)
    if options.check_only:
        return
    first, last = map(int, options.frames.split("-")) if options.frames else (1, stage.scene.frame_end)
    say("DONE", **render(stage, options.out, first, last))


if __name__ == "__main__":
    try:
        main()
    except SceneError as problem:
        say("ERROR", code=problem.code, message=str(problem))
        sys.exit(4)
