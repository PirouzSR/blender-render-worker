"""Shared fixtures: a real brief, a scriptable stand-in for Blender, and a worker that uses it."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.config import Settings
from app.fonts import BOLD, Font
from app.models import JobManifest, ProductionBrief

ROOT = Path(__file__).resolve().parents[1]
FONTS_DIR = Path(os.environ.get("FONTS_DIR") or ROOT / "assets/fonts")
TOKEN = "test-token-" * 4
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def ffmpeg_can_burn_captions() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False)
    return " ass " in filters.stdout


needs_ffmpeg = pytest.mark.skipif(not ffmpeg_can_burn_captions(), reason="needs FFmpeg with libass")


@pytest.fixture
def example() -> dict:
    return json.loads((ROOT / "examples" / "interference_job.json").read_text(encoding="utf-8"))


@pytest.fixture
def small(example: dict) -> dict:
    """The example as a five second film in the smallest size."""
    data = copy.deepcopy(example)
    data |= {"job_id": "small-001", "duration_seconds": 5, "resolution": [270, 480], "fps": 24}
    data["scenes"] = [
        {"template": "resultant_wave", "duration_seconds": 3},
        {"template": "takeaway", "duration_seconds": 2, "params": {"caveat": "Only here."}},
    ]
    data["script"] = "Two waves can cancel. Only here."
    return data


@pytest.fixture
def brief(small: dict) -> ProductionBrief:
    return ProductionBrief.model_validate(small)


@pytest.fixture(scope="session")
def bold() -> Font:
    return Font(FONTS_DIR / BOLD)


# Behaves like scenes/render.py as far as the worker can see. `faults.json` next to it holds, per
# device, a list of what successive runs do wrong; an empty list means the run works.
_FAKE_BLENDER = """#!{python}
import json, os, pathlib, signal, struct, subprocess, sys, time, zlib
here = pathlib.Path(__file__).parent
if "--version" in sys.argv:
    print("Blender 0.0.0 fake"); sys.exit(0)
argv = sys.argv[sys.argv.index("--") + 1:]
options = dict(zip(argv[::2], argv[1::2]))
device, out = options["--device"], pathlib.Path(options["--out"])
plan = json.loads(pathlib.Path(options["--plan"]).read_text())
with (here / "calls.jsonl").open("a") as calls:
    calls.write(json.dumps({{"device": device, "argv": sys.argv[1:], "env": sorted(os.environ)}}) + "\\n")
faults = json.loads((here / "faults.json").read_text())
diagnostic = "--frames" in options
fault = None if diagnostic else (faults.get(device) or [None]).pop(0)
if not diagnostic:
    (here / "faults.json").write_text(json.dumps(faults))  # without the fault that was just taken
def say(kind, **data): print("MW_" + kind, json.dumps(data), flush=True)
def fail(code, text): say("ERROR", code=code, message=text); sys.exit(4)
if device == "gpu" and faults.get("no_gpu"): fail("gpu_unavailable", "only a software renderer is visible: llvmpipe")
if isinstance(fault, int) and not (out / f"frame_{{fault:05d}}.png").exists(): stop_at = fault
else: stop_at = None
if fault == "layout": fail("text_too_long", "headline does not fit")
say("START", engine="FAKE", renderer="fake " + device, blender_version="0.0.0")
for name in ("--blend", "--layout"):
    if name in options: pathlib.Path(options[name]).write_text("{{}}")
def png(w, h, frame):
    paper, ink = bytes((234, 241, 225)) * w, bytes((19, 33, 43)) * w
    if fault == "lost" and frame == 60: paper = ink = bytes(3 * w)
    top = 60 + (0 if fault == "frozen" else frame % 200)
    rows = b"".join(b"\\0" + (ink if top <= y < top + 24 and fault != "blank" else paper) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    head = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")
first, last = map(int, options["--frames"].split("-")) if diagnostic else (1, plan["scenes"][-1]["last"])
out.mkdir(parents=True, exist_ok=True)
new = 0
for done, frame in enumerate(range(first, last + 1), 1):
    if frame == stop_at: fail("render_failed", f"frame {{frame}} came out empty")
    if fault == "crash" and done == 40: os.kill(os.getpid(), signal.SIGSEGV)
    if str(fault).startswith("hang") and done == int(fault[4:] or 40):  # "hang90": later than usual
        child = subprocess.Popen(["sleep", "300"]); (here / "child.pid").write_text(str(child.pid)); time.sleep(300)
    target = out / f"frame_{{frame:05d}}.png"
    if not target.exists():
        partial = out / "partial.png"  # like the real one: a stop never leaves half a frame under the final name
        partial.write_bytes(png(plan["width"], plan["height"], frame)); partial.replace(target); new += 1
    if faults.get("slow") and not diagnostic: time.sleep(faults["slow"])
    say("PROGRESS", done=done, total=last - first + 1)
say("DONE", rendered=new, seconds=0.5)
"""


class FakeBlender:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / "blender"
        self.path.write_text(_FAKE_BLENDER.format(python=sys.executable), encoding="utf-8")
        self.path.chmod(self.path.stat().st_mode | stat.S_IXUSR)
        self.faults()

    def faults(self, **faults: object) -> None:
        (self.folder / "faults.json").write_text(json.dumps(faults), encoding="utf-8")

    @property
    def calls(self) -> list[dict]:
        """Render calls only, without the test pictures of the start-up."""
        path = self.folder / "calls.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        return [call for call in map(json.loads, lines) if "--frames" not in call["argv"]]


@pytest.fixture
def blender(tmp_path: Path) -> FakeBlender:
    folder = tmp_path / "bin"
    folder.mkdir()
    return FakeBlender(folder)


# Behaves like app/sound/narrator.py. It hums instead of speaking, 0.06 s for every letter. `voice.json` next to it lists
# what successive runs do wrong.
_FAKE_NARRATOR = """
import hashlib, json, pathlib, sys, time
sys.path.insert(0, {worker!r})
here = pathlib.Path(__file__).parent
faults = json.loads((here / "voice.json").read_text())
if "--check" in sys.argv:
    if faults.get("missing"): print("no model here"); sys.exit(1)
    print("VOICE " + json.dumps({{"model": "fake voice"}})); sys.exit(0)
with (here / "voice.calls").open("a") as calls: calls.write("call\\n")
fault = (faults.get("runs") or [None]).pop(0)
(here / "voice.json").write_text(json.dumps(faults))
if fault == "crash": print("RuntimeError: the model is broken"); sys.exit(1)
if fault == "full": print("OSError: [Errno 28] No space left on device"); sys.exit(1)
if fault == "hang": time.sleep(300)
while fault == "slow": print("SPOKEN a part of scene 1", flush=True); time.sleep(0.3)
import numpy as np
from app.sound import dsp
from app.sound.records import Clip, Speech, SpeechRequest, SpokenScene
from app.sound.timeline import speed_for
raw, out = pathlib.Path(sys.argv[1]).read_bytes(), pathlib.Path(sys.argv[2])
scenes = []
for scene in SpeechRequest.model_validate_json(raw).scenes:
    lengths = [faults.get("seconds_per_letter", 0.06) * len(s.caption) for s in scene.sentences]
    speed, clips = speed_for(scene.shape, lengths), []
    for i, (sentence, length) in enumerate(zip(scene.sentences, lengths)):
        t = np.arange(round(length / speed * 48000)) / 48000
        hum = sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((190, 380, 760, 1520, 3040), 1))
        x = 0.1 * hum * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))
        path = out / f"scene{{scene.scene:02d}}_{{i + 1:02d}}.wav"
        dsp.write_wav(path, dsp.edges(x, 0.02, 0.03))
        marks = [len(t) / 48000 * n / len(sentence.marks) for n in range(len(sentence.marks))]
        clips.append(Clip(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), seconds=len(t) / 48000, marks=marks))
    scenes.append(SpokenScene(scene=scene.scene, speed=speed, clips=clips))
    print("SPOKEN", flush=True)
speech = Speech(request_sha256=hashlib.sha256(raw).hexdigest(), voice="fake voice", scenes=scenes)
(out / "speech.json").write_text(speech.model_dump_json())
"""


class FakeVoice:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / "narrator.py"
        self.path.write_text(_FAKE_NARRATOR.format(worker=str(ROOT / "worker")), encoding="utf-8")
        self.faults()

    def faults(self, **faults: object) -> None:
        (self.folder / "voice.json").write_text(json.dumps(faults), encoding="utf-8")

    @property
    def calls(self) -> int:
        path = self.folder / "voice.calls"
        return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


@pytest.fixture
def voice(tmp_path: Path) -> FakeVoice:
    folder = tmp_path / "voice"
    folder.mkdir()
    return FakeVoice(folder)


@pytest.fixture
def spoken(small: dict) -> dict:
    """The small film with everything that the sound can do: 4 s with a tone and three sentences, then 3 s."""
    data = copy.deepcopy(small)
    data |= {"job_id": "spoken-001", "duration_seconds": 10, "audio": {"music": "pulse"}}
    data["scenes"] = [
        {"template": "resultant_wave", "duration_seconds": 7, "tone_hz": 1000,
         "narration": "Is wave A a tone? Now B gets late. It is gone."},
        {"template": "takeaway", "duration_seconds": 3, "narration": "Only here.", "params": {"caveat": "Only here."}},
    ]  # fmt: skip
    return data


@pytest.fixture
def settings(tmp_path: Path, blender: FakeBlender, voice: FakeVoice) -> Settings:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return Settings(
        api_token=TOKEN,
        workspace_root=workspace.resolve(),
        scenes_dir=ROOT / "scenes",
        fonts_dir=FONTS_DIR,
        blender_bin=str(blender.path),
        narrator=(sys.executable, str(voice.path)),
        min_free_disk_gb=0,
        stall_timeout_s=30,
    )


def wait_for(condition, timeout_s: float = 30):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if result := condition():
            return result
        time.sleep(0.02)
    raise AssertionError("condition was not met in time")


def wait_until_done(worker, job_id: str, timeout_s: float = 40) -> JobManifest:
    def finished() -> JobManifest | None:
        manifest = worker.store.load(job_id)
        return manifest if manifest.status.terminal and job_id not in worker.snapshot()[1] else None

    return wait_for(finished, timeout_s)
