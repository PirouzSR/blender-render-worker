"""Writes schemas/*.schema.json from the models in worker/app/models.py. `--check` only compares.

python scripts/export_schemas.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "worker"))

from app import models  # noqa: E402

SCHEMAS = {
    "production_brief": (models.ProductionBrief, "validation"),
    "job_submission": (models.JobSubmission, "serialization"),
    "job_status": (models.JobManifest, "serialization"),
    "artifact_manifest": (models.ArtifactManifest, "serialization"),
    "qc_report": (models.QcReport, "serialization"),
    "health": (models.Health, "serialization"),
}


def main() -> int:
    outdated = []
    for name, (model, mode) in SCHEMAS.items():
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema"} | model.model_json_schema(mode=mode)
        text = json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
        path = ROOT / "schemas" / f"{name}.schema.json"
        if path.exists() and path.read_text(encoding="utf-8") == text:
            continue
        outdated.append(path.name)
        if "--check" not in sys.argv:
            path.write_text(text, encoding="utf-8")
    print(f"{'outdated' if '--check' in sys.argv else 'written'}: {', '.join(outdated) or 'nothing'}")
    return 1 if outdated and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
