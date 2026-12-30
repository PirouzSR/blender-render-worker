# Contributing

Bug reports, ideas and pull requests are welcome. For a larger change, open an issue first. Contributions are
accepted under the licence of the project, GPL-3.0-or-later. Never put a token, a private address or a real
brief into an issue; report security problems as described in [SECURITY.md](SECURITY.md).

| Folder | Content |
|---|---|
| `worker/` | API, queue, encoding, quality check, `Dockerfile` |
| `scenes/` | Scene templates and the Blender entry point; colours and layout in `scenes/lib/style.py` |
| `schemas/` | JSON schemas, generated from `worker/app/models.py` |
| `examples/` | A complete brief |
| `assets/` | Sources and licences of everything that appears in a film |
| `truenas/` | The custom app and the catalog app for TrueNAS |
| `tests/` | Unit, pipeline and Blender tests |

## Build and test

```bash
docker build --platform linux/amd64 -f worker/Dockerfile -t blender-render-worker:dev .
```

The tests need Python 3.13, FFmpeg with libass and the font Inter (Debian: `fonts-inter`; elsewhere set
`FONTS_DIR`). Tests that miss FFmpeg are skipped.

```bash
pip install --require-hashes -r worker/requirements-dev.txt
```

```bash
ruff check . && ruff format --check . && python scripts/validate_assets.py && pytest -n auto
```

The scene code has its own tests inside the real Blender:

```bash
docker run --rm --init --tmpfs /tmp -v "$PWD:/repo:ro" blender-render-worker:dev blender --background --factory-startup --python-exit-code 3 --python /repo/tests/blender/check_scenes.py
```

After a change of `worker/app/models.py` run `python scripts/export_schemas.py`. After a change of
`worker/requirements*.in` run the `pip-compile` command from the head of the `.txt` file.

## Add a scene template

1. Parameters and a scene class in `worker/app/models.py`, added to the union `Scene` there. Give every field a type
   and bounds; none may become a path, a command or code. Texts beyond `headline` also belong in
   `ProductionBrief.texts()`, so that letters the font does not have are refused.
2. A drawing function in `scenes/templates/` and an entry in `scenes/templates/__init__.py`.
3. A case in `tests/blender/check_scenes.py`, a row in the table of `docs/API.md`, and new schemas:
   `python scripts/export_schemas.py`.

## Release

1. Set the new version in `worker/app/__init__.py` and in the catalog app (`app_version` in `app.yaml`, `tag` in
   `ix_values.yaml`), and describe it in `CHANGELOG.md`. A test compares the four places.
2. Push to `main` and wait until the checks are green.
3. Push the tag:

   ```bash
   git tag v0.1.0 && git push origin v0.1.0
   ```

CI builds and tests the image again and publishes exactly this image under three tags, for example `0.1.0`, `0.1`
and `latest`. Then it creates the release on GitHub with the text from the changelog. A published version is never
overwritten.

Two switches on GitHub are needed once:

- The package of a first release is private. TrueNAS and everybody else can fetch it only after it is made public:
  package page > *Package settings* > *Change visibility*.
- The link in [SECURITY.md](SECURITY.md) works for others only while *Private vulnerability reporting* is on: repository
  *Settings* > *Advanced Security*. It is available once the repository is public.

The Python base image is pinned by its digest, twice in `worker/Dockerfile` and once in `.github/workflows/ci.yml`.
Dependabot changes only the Dockerfile; a test fails until the workflow follows.

## Catalog app of TrueNAS

`truenas/ix-dev/community/blender-render-worker` has the layout of [truenas/apps](https://github.com/truenas/apps).
This runs their checks and their test deployment on it; CI does the same:

```bash
scripts/check_catalog_app.sh
```

To propose the app to the official catalog:

1. Publish a release first and make the package public; their checks fetch the image.
2. Open an issue with the *app request* template in their repository and wait for an answer.
3. Run the script against today's catalog, `scripts/check_catalog_app.sh master`. If the default port is taken by
   now, use the next free one it prints.
4. Fork their repository, copy the folder to `ix-dev/community/`, and open a pull request with the *app addition*
   template. Attach `truenas/icon.png` and a picture from `docs/images/`: their reviewers put these on their own
   server, so the address in `icon:` works only after that.

After it is accepted, their bot follows our releases. No pull request is needed for a new version.
