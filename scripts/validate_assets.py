"""Checks assets/manifest.json: every asset has a source and a licence we accept, every file is listed.

python scripts/validate_assets.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError

ROOT = Path(__file__).resolve().parents[1]
NOT_ASSETS = {"README.md", "manifest.json", ".DS_Store"}
# Licences that allow commercial use in a video without a share-alike duty on the film.
ACCEPTED_LICENCES = {"CC0-1.0", "CC-BY-4.0", "OFL-1.1", "MIT", "Apache-2.0", "original-work"}
Text = Annotated[str, Field(min_length=1)]


class AssetFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: Text
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]
    name: Text
    version: Text
    kind: Literal["font", "image", "model", "texture", "audio", "voice"]
    author: Text
    source_url: HttpUrl
    licence: Text
    licence_url: HttpUrl
    attribution_in_description: bool = Field(description="Must the video description name the author?")
    stored: Literal["repository", "image"] = Field(description="'image': installed by worker/Dockerfile")
    used_for: Text
    retrieved: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    files: list[AssetFile] = Field(min_length=1)


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    assets: list[Asset]


def problems(folder: Path) -> list[str]:
    try:
        manifest = Manifest.model_validate_json((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        return [f"manifest.json: {error}"]
    found = []
    ids = [asset.id for asset in manifest.assets]
    found += [f"{name}: the id is used twice" for name in sorted({i for i in ids if ids.count(i) > 1})]
    listed = {}
    for asset in manifest.assets:
        if asset.licence not in ACCEPTED_LICENCES:
            found.append(f"{asset.id}: licence {asset.licence} is not on the accepted list")
        if asset.licence.startswith("CC-BY") and not asset.attribution_in_description:
            found.append(f"{asset.id}: {asset.licence} needs an attribution")
        if asset.stored == "repository":
            listed |= {file.path: file.sha256 for file in asset.files}
    present = {
        p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file() and p.name not in NOT_ASSETS
    }
    found += [f"{path}: not listed in manifest.json" for path in sorted(present.keys() - listed.keys())]
    found += [f"{path}: listed, but the file is missing" for path in sorted(listed.keys() - present.keys())]
    found += [
        f"{path}: the content does not match its checksum"
        for path in sorted(present.keys() & listed.keys())
        if hashlib.sha256(present[path].read_bytes()).hexdigest() != listed[path]
    ]
    return found


def main() -> int:
    found = problems(ROOT / "assets")
    print("\n".join(found) or "assets: ok")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
