# HTTP API

Every path, `/health` included, needs `Authorization: Bearer <WORKER_API_TOKEN>`. Answers are JSON. The
exact shapes are in `schemas/`, a complete brief is in `examples/interference_job.json`.

| Request | Answer |
|---|---|
| `GET /health` | 200 `ok` or `degraded`, 503 `error`; lists the problems |
| `POST /v1/jobs` | 202 accepted, 200 already known, see below |
| `GET /v1/jobs/{job_id}` | status, progress, warnings, error, artifacts |
| `GET /v1/jobs/{job_id}/artifacts` | paths, sizes and checksums only; the API serves no files |
| `POST /v1/jobs/{job_id}/cancel` | 202 is being stopped, 200 is over; `status` says how |

Errors look like `{"detail": {"code": "job_id_taken", "message": "…"}}`. On every path: 401 `unauthorized` when the token
is missing or wrong. On the paths of a job: 404 `job_not_found`, and 500 `job_state_corrupt` when its files are damaged.

## Submitting

| Situation | Answer |
|---|---|
| New `job_id` | 202 |
| Same `job_id`, same film | 200, `duplicate: true`, nothing is rendered twice. Only `approval` may differ |
| Same `job_id`, other content | 409 `job_id_taken` |
| `approval.state` is not `approved` | 403 `not_approved` |
| The brief breaks a rule of the schema | 422 `invalid_request`, names the fields |
| A point of a `takeaway` is too wide for its line | 422 `text_too_long` |
| Characters the font does not have, such as emoji, ⁻ or ′ | 422 `unsupported_characters` |
| Body over 256 KB | 413 `payload_too_large` |
| Too many jobs waiting | 429 `queue_full` |
| Disk nearly full | 507 `disk_full` |

A failed or cancelled job is final. To render it again, submit it under a new `job_id`; the old folder with
its logs stays.

## The brief

- `job_id`: 3 to 80 letters, digits, `-`, `_`; the first is a letter or digit.
- `topic`: 3 to 200 characters. Required, only for your records.
- `scenes`: 1 to 12 objects with `template`, `duration_seconds` (at least 1) and, optional, `params` and `narration`.
- `duration_seconds`: 5 to 90, and exactly the sum of the scene durations.
- `resolution`: a list, `[1080, 1920]`; `[720, 1280]`, `[540, 960]` and `[270, 480]` for previews. `fps`: 24, 25, 30, 50 or 60.
- `script`: becomes the captions, unless scenes carry their own `narration`, which is then shown during that scene.
- `approval`: `{"state": "approved", "approved_by": "…", "approved_at": "…"}`, see [below](#approval).
- `burn_captions`: `false` leaves the captions out of the picture; the subtitle file is still written.
- Unknown fields are rejected. No field is ever used as a path, a command or code.

| Template | Parameters (all optional) |
|---|---|
| `wave_pair` | `headline`, `amplitude_a`, `amplitude_b` (0.1–1), `cycles_visible` (1–4), `cycles_per_second` (0–1), `phase_start_deg`, `phase_end_deg` |
| `resultant_wave` | the same; also draws the sum and its amplitude. Below about 0.35 the line of a wave covers its hatching |
| `takeaway` | `headline`, `points` (1–4), `caveat` |

In a `takeaway` the points arrive one after the other and the caveat comes last. Plan about 6 s for three points
and a caveat, 8 s for four; the worker warns when a caveat is on screen too briefly to be read.

### Approval

The worker refuses a brief whose `approval.state` is not `approved`. This stops a client that forgot to ask. It does
not prove that a person agreed, because the field is part of the brief and the token does not say who sends it.

If something other than a person writes your briefs, such as a language model:

- Let the client remove `approval` from every brief it receives and set the field itself, only after a step that a
  person takes there.
- Never give the token to the author of the briefs.

## Job states

`queued → validating → rendering → encoding → qc → succeeded`, or `failed` / `cancelled` from any of them.

| `error.code` | Meaning |
|---|---|
| `text_too_long`, `outside_safe_area`, `text_overlap` | The texts do not fit; shorten them |
| `render_failed` | Blender failed on every allowed device |
| `render_timeout` | Longer than `RENDER_TIMEOUT_SECONDS` |
| `encode_failed` | FFmpeg failed |
| `qc_failed`, `qc_unreadable` | The film did not pass; `qc.json` says which check. Do not publish it |
| `interrupted_too_often` | The worker died or the disk ran full several times during this job |
| `internal_error`, `physics_mismatch`, `geometry_missing`, `text_too_small`, `brief_unreadable` | A defect in the worker or its files; see the log |

## Advice for clients

- Retry a `POST` with the same `job_id` after a network error, and later after 429 or 507; that is safe.
- Poll once or twice a minute. Stop at `succeeded`, `failed` or `cancelled`.
- `warnings` matter: a fall-back to the CPU or texts that go by too fast appear there.
