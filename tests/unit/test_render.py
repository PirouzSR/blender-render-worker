import json

import pytest

from app.procs import JobLog, StopSignal
from app.render import blender_argv, blender_env, build_plan, cpu_threads, run_blender


@pytest.mark.parametrize(
    ("content", "expected"), [("100000 100000", 1), ("150000 100000", 2), ("50000 100000", 1), ("max 100000", None)]
)
def test_threads_follow_the_limit_of_the_container(tmp_path, monkeypatch, content, expected):
    monkeypatch.setattr("os.process_cpu_count", lambda: 8)
    (tmp_path / "cpu.max").write_text(content)
    assert cpu_threads(tmp_path / "cpu.max") == (expected or 8)
    assert cpu_threads(tmp_path / "missing") == 8


def test_exit_code_is_set_before_the_script_runs(settings, tmp_path):
    argv = blender_argv(settings, tmp_path / "plan.json", tmp_path, "gpu")
    assert argv.index("--python-exit-code") < argv.index("--python") < argv.index("--")
    assert argv[argv.index("--gpu-backend") + 1] == "opengl"


def test_only_nvidia_may_answer_on_the_gpu(settings):
    assert blender_env(settings, "gpu")["__EGL_VENDOR_LIBRARY_FILENAMES"] == str(settings.egl_vendor_file)
    assert "__EGL_VENDOR_LIBRARY_FILENAMES" not in blender_env(settings, "cpu")


def test_plan_holds_only_what_is_drawn(settings, brief):
    plan = build_plan(brief, settings)
    assert set(plan) == {"width", "height", "fps", "seed", "fonts_dir", "scenes"}
    assert [(s["first"], s["last"]) for s in plan["scenes"]] == [(1, 72), (73, 120)]
    assert brief.script not in json.dumps(plan)


def test_crash_report_ends_up_in_the_log_and_leftovers_are_gone(tmp_path):
    script = tmp_path / "blender"
    script.write_text('#!/bin/sh\necho "$TMPDIR" > "$HOME/where"\necho backtrace > "$TMPDIR/scene.crash.txt"\nexit 1\n')
    script.chmod(0o755)
    log = tmp_path / "log"
    run_blender(
        [str(script)], env={"HOME": str(tmp_path)}, log=JobLog(log), stop=StopSignal(), timeout_s=10, stall_timeout_s=10
    )
    assert "[crash] backtrace" in log.read_text()
    folder = (tmp_path / "where").read_text().strip()
    assert folder.split("/")[-1].startswith("render-")
    from pathlib import Path

    assert not Path(folder).exists()
