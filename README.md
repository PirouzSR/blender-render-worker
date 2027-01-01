# blender-render-worker

One container that turns a short brief in JSON into a finished vertical video with sound. A voice speaks the text,
Blender draws the picture to it, FFmpeg burns in the captions and encodes it, and a quality check inspects the result
before the job counts as done. Any automation tool that can send an HTTP request can drive it, for example n8n.

![Three frames of the example film: two waves, their sum, and a closing list](docs/images/example.png)

```text
your client ── POST /v1/jobs ──▶ worker ──▶ voice ──▶ mix ──▶ Blender 5.2 LTS ──▶ FFmpeg ──▶ QC ──▶ final.mp4
            ◀─ GET /v1/jobs/… ──
```

- **Safe to feed from a language model.** Every field of a brief is typed and bounded. None of them can become a
  path, a command, Blender Python or an FFmpeg argument.
- **With sound, made for phones.** A narrator, music that is composed for each film, quiet effects, and tones that match
  the waves on screen. All of it runs in the container, without a service, an account or a licence to buy; see
  [sound](docs/SOUND.md).
- **Nothing half-finished.** A film counts only after 21 checks on the encoded file, more with sound. Before the first
  frame, the scene is measured: are the curves and their hatching right, do all texts fit, does nothing overlap?
- **Survives trouble.** Jobs live in plain files, continue after a restart and wait when the disk is full.
- **GPU or CPU.** It tries an NVIDIA card first and falls back to the processor.
- **Private.** Every request needs a token. The container runs without root, without extra rights and without
  access to Docker.

**State:** early. It works end to end on the CPU and on an NVIDIA card; `/health` says which device it can use.
The way with a card was confirmed on real hardware on 2026-12-30, with version 0.1.0: 206 s for the 28 s example
in 1080 × 1920, drawn by EEVEE, 0.246 s per frame. The look since 0.2.0 and the sound since 0.3.0 have not been timed
there yet. There are three scene templates, all about waves, and one voice, in English. The TrueNAS guide follows
the source code of TrueNAS. Its custom app was installed on a real system, with version 0.1.0; the catalog app has
not been tried yet.

## Install

**On TrueNAS:** [guide with updates](docs/TRUENAS.md).

**On any x86-64 machine with Docker:**

```bash
git clone https://github.com/PirouzSR/blender-render-worker && cd blender-render-worker
```

```bash
export WORKER_API_TOKEN="$(openssl rand -hex 32)"; mkdir -p workspace
```

```bash
docker run -d --name render-worker --platform linux/amd64 --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp -p 127.0.0.1:8000:8000 -e WORKER_API_TOKEN -v "$PWD/workspace:/workspace" ghcr.io/pirouzsr/blender-render-worker:latest
```

Then render a small film. The script needs only Python:

```bash
python3 scripts/smoke_test.py http://127.0.0.1:8000
```

The film is in `workspace/jobs/smoke-…/exports/final.mp4`. For an NVIDIA card add `--gpus all` to `docker run`; on
Linux this needs the driver and the [NVIDIA Container Toolkit](https://docs.docker.com/engine/containers/gpu/). Without
a card, `-e RENDER_DEVICE=cpu` avoids the warning about it. Macs with Apple silicon work too, but slowly, because the
processor is emulated.

## Use

```bash
curl -H "Authorization: Bearer $WORKER_API_TOKEN" -H "Content-Type: application/json" -d @examples/interference_job.json http://127.0.0.1:8000/v1/jobs
```

That is the film in the picture, 28 seconds in 1080 × 1920, without sound. On a CPU it takes a while: 19 minutes on a
Mac that emulates the processor. `examples/tone_job.json` is one with sound. Requests and error codes are in the
[API guide](docs/API.md); every field of a brief with its limits is in [`schemas/production_brief.schema.json`](schemas/production_brief.schema.json).

## Settings

Environment variables. Only the token is required.

| Variable | Default | Meaning |
|---|---|---|
| `WORKER_API_TOKEN` | | At least 32 characters without spaces |
| `RENDER_DEVICE` | `auto` | `auto`: GPU, else CPU. `gpu`: never the CPU. `cpu`: never the GPU |
| `REQUIRE_APPROVAL` | `true` | Refuse briefs without `approval.state: "approved"`. The worker cannot tell who set it, see [approval](docs/API.md#approval) |
| `MAX_CONCURRENT_RENDERS` | `1` | Films at the same time, up to 4 |
| `MAX_QUEUED_JOBS` | `20` | More are refused |
| `MIN_FREE_DISK_GB` | `5` | Below this, new jobs are refused and waiting ones wait |
| `RENDER_TIMEOUT_SECONDS` | `43200` | Longest time for all frames of a film |
| `STALL_TIMEOUT_SECONDS` | `600` | Longest time for a single frame |
| `SPEECH_TIMEOUT_SECONDS` | `1200` | Longest time for the voice of a film; it needs seconds |
| `ENCODE_TIMEOUT_SECONDS` | `1800` | Longest time for encoding |
| `MAX_INTERRUPTIONS` | `3` | So many crashes a job survives; the next one ends it |
| `MAX_BODY_BYTES` | `262144` | Largest brief |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `PORT` | `8000` | Port inside the container |

## More

[API](docs/API.md) · [sound](docs/SOUND.md) · [TrueNAS](docs/TRUENAS.md) · [operations and troubleshooting](docs/OPERATIONS.md) ·
[architecture](docs/ARCHITECTURE.md) · [contributing, tests and releases](CONTRIBUTING.md) ·
[security](SECURITY.md) · [changes](CHANGELOG.md)

## Licence

[GPL-3.0-or-later](LICENSE), like Blender, whose Python interface the scene code uses. The films you make are
yours. The container image also contains Blender, FFmpeg and other programs under their own licences, see
[third-party notices](THIRD_PARTY_NOTICES.md).

This project is not affiliated with or endorsed by the Blender Foundation, TrueNAS, NVIDIA or n8n. Their names
belong to their owners.
