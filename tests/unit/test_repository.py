"""Files outside the code that have to stay in step with it."""

import hashlib
import json
import re
import subprocess
import sys

import pytest
from conftest import ROOT

from app import __version__
from app.config import ConfigError, Settings
from app.models import ProductionBrief

sys.path.insert(0, str(ROOT / "scripts"))

from validate_assets import problems


def test_schemas_are_up_to_date():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/export_schemas.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout


def test_the_example_with_sound_is_a_good_brief():
    brief = ProductionBrief.model_validate_json((ROOT / "examples/tone_job.json").read_text(encoding="utf-8"))
    assert brief.narrated
    assert brief.approved
    assert brief.scenes[0].tone_hz == 440


def test_brief_without_optional_fields_is_accepted():
    """Scenes without parameters or narration take their defaults."""
    brief = ProductionBrief.model_validate(
        {
            "job_id": "interference-001",
            "topic": "Destructive interference",
            "duration_seconds": 28,
            "aspect_ratio": "9:16",
            "resolution": [1080, 1920],
            "fps": 30,
            "script": "Two waves can cancel when they arrive with equal amplitude and opposite phase...",
            "scenes": [
                {"template": "wave_pair", "duration_seconds": 12},
                {"template": "resultant_wave", "duration_seconds": 10},
                {"template": "takeaway", "duration_seconds": 6},
            ],
            "sources": ["https://example.org/source"],
            "approval": {"state": "approved"},
        }
    )
    assert brief.approved
    assert brief.total_frames == 840


@pytest.mark.parametrize("path", ["truenas/custom-app.yaml", ".env.example"])
def test_the_worker_does_not_start_with_the_token_of_a_template(path):
    value = re.search(r"WORKER_API_TOKEN[:=]\s*\"?([^\"\s]+)", (ROOT / path).read_text(encoding="utf-8")).group(1)
    with pytest.raises(ConfigError, match="placeholder"):
        Settings.from_env({"WORKER_API_TOKEN": value})


def test_every_file_names_the_same_version():
    """The release publishes __version__; the catalog app and the changelog have to follow it."""
    catalog = ROOT / "truenas/ix-dev/community/blender-render-worker"
    found = {
        name: re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE).group(1)
        for name, path, pattern in (
            ("app.yaml", catalog / "app.yaml", r"^app_version: (\S+)$"),
            ("ix_values.yaml", catalog / "ix_values.yaml", r"blender-render-worker\n    tag: \"([^\"]+)\""),
            ("CHANGELOG.md", ROOT / "CHANGELOG.md", r"^## (\S+)"),
        )
    }
    assert found == dict.fromkeys(found, __version__)


def test_copies_of_a_pinned_version_agree():
    dockerfile = (ROOT / "worker/Dockerfile").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert len(set(re.findall(r"python:\S+@sha256:\w+", dockerfile + workflow))) == 1
    # The image has to come with a link to the source code of exactly this Blender.
    blender = re.search(r"/blender-([\d.]+)-linux-x64", dockerfile).group(1)
    assert f"/source/blender-{blender}.tar.xz" in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")


def test_the_voice_does_not_phone_home():
    """onnxruntime sends usage data to its maker unless this is set before it loads."""
    narrator = (ROOT / "worker/app/sound/narrator.py").read_text(encoding="utf-8")
    assert narrator.index('os.environ["ORT_DISABLE_TELEMETRY"] = "1"') < narrator.index("import onnxruntime")
    assert "ORT_DISABLE_TELEMETRY=1" in (ROOT / "worker/Dockerfile").read_text(encoding="utf-8")


def test_the_settings_of_the_catalog_app_exist():
    """A typing mistake in a variable name would be ignored without a word."""
    template = ROOT / "truenas/ix-dev/community/blender-render-worker/templates/docker-compose.yaml"
    names = re.findall(r'add_env\("(\w+)"', template.read_text(encoding="utf-8"))
    config = (ROOT / "worker/app/config.py").read_text(encoding="utf-8")
    assert names
    assert [name for name in names if f'"{name}"' not in config] == []


def test_added_licence_texts_reach_the_image_and_the_notices():
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    files = sorted((ROOT / "worker/licenses").iterdir())
    assert files
    assert all(f"/opt/render-worker/licenses/{file.name}" in notices for file in files)
    assert "COPY worker/licenses /opt/render-worker/licenses" in (ROOT / "worker/Dockerfile").read_text("utf-8")
    assert "!worker/licenses" in (ROOT / ".dockerignore").read_text("utf-8").splitlines()


# --- assets ---------------------------------------------------------------------------------------


@pytest.fixture
def assets(tmp_path):
    entry = json.loads((ROOT / "assets/manifest.json").read_text(encoding="utf-8"))["assets"][0]
    (tmp_path / "a.png").write_bytes(b"picture")
    entry |= {
        "stored": "repository",
        "files": [{"path": "a.png", "sha256": hashlib.sha256(b"picture").hexdigest()}],
    }

    def check(**changes):
        (tmp_path / "manifest.json").write_text(json.dumps({"schema_version": 1, "assets": [entry | changes]}))
        return problems(tmp_path)

    return check, tmp_path


def test_real_assets_are_in_order():
    assert problems(ROOT / "assets") == []


def test_what_the_image_downloads_is_what_the_manifest_lists():
    entries = json.loads((ROOT / "assets/manifest.json").read_text(encoding="utf-8"))["assets"]
    dockerfile = (ROOT / "worker/Dockerfile").read_text(encoding="utf-8")
    files = [file for entry in entries if entry["stored"] == "image" for file in entry["files"]]
    assert files
    for file in files:
        assert re.search(rf"sha256:{file['sha256']} (.*\n)?.*/{re.escape(file['path'])} ", dockerfile), file["path"]


def test_good_entry(assets):
    assert assets[0]() == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"licence": "CC-BY-NC-4.0"}, "not on the accepted list"),
        ({"licence": ""}, "licence"),
        ({"licence": "CC-BY-4.0"}, "needs an attribution"),
        ({"files": [{"path": "a.png", "sha256": "0" * 64}]}, "does not match"),
        ({"files": [{"path": "b.png", "sha256": "0" * 64}]}, "missing"),
    ],
)
def test_bad_entries_are_found(assets, changes, message):
    assert any(message in problem for problem in assets[0](**changes))


def test_file_without_an_entry_is_found(assets):
    check, folder = assets
    (folder / "sub").mkdir()
    (folder / "sub/unknown.jpg").write_bytes(b"?")
    assert check() == ["sub/unknown.jpg: not listed in manifest.json"]
