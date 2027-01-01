# HTTP API

Every path, `/health` included, needs `Authorization: Bearer <WORKER_API_TOKEN>`. Answers are JSON. The
exact shapes are in `schemas/`. `examples/interference_job.json` is a complete silent brief,
`examples/tone_job.json` one with sound.

| Request | Answer |
|---|---|
| `GET /health` | 200 `ok` or `degraded`, 503 `error`; lists the problems |
| `POST /v1/jobs` | 202 accepted, 200 already known, see below |
| `GET /v1/jobs/{job_id}` | status, progress, warnings, error, artifacts |
| `GET /v1/jobs/{job_id}/artifacts` | paths, sizes and checksums only; the API serves no files |
| `POST /v1/jobs/{job_id}/cancel` | 202 is being stopped, 200 is over; `status` says how |

Errors look like `{"detail": {"code": "job_id_taken", "message": "…"}}`. On every path: 401 `unauthorized` when the
token is missing or wrong. On the paths of a job: 404 `job_not_found`, and 500 `job_state_corrupt` when its files are
damaged.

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
| The voice has no rule for a sign, number or unit, such as `10:30`, `1,5`, `*` or `5 khz` | 422 `unspeakable_text`, names scene and sign |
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
- `resolution`: a list, `[1080, 1920]`; `[720, 1280]`, `[540, 960]` and `[270, 480]` for previews. `fps`: 24, 25, 30,
  50 or 60.
- `script`: becomes the captions, unless scenes carry their own `narration`, which is then shown during that scene.
- `audio`: see [sound](#sound). Without it the film is silent.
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

### Sound

`"audio": {}` is enough for voice, music and effects. [How it works](SOUND.md).

| Field of `audio` | Values | Default |
|---|---|---|
| `voice` | `narrator` speaks the `narration` of the scenes, not the `script`; `none` | `narrator` |
| `music` | `auto` picks a mood by the `job_id`; `notebook`, `pulse`, `glass`, `clockwork`, `dusk`, `sunrise`; `none` | `auto` |
| `effects` | `true`, `false` | `true` |
| `tighten` | `true` ends a scene soon after its last word; `false` keeps the lengths of the brief | `true` |
| `key_scene` | number of the scene with the key moment, where the music rises; `null` lets the worker choose | `null` |
| `pronunciations` | up to 20 objects `{"word": "Fourier", "say": "foor-ee-ay"}` | `[]` |

- `word`: 1 to 40 letters, digits, `'` and `-`, one word, each only once. It also counts with `'s` behind it, and
  capitals make no difference. `say`: up to 60 letters from A to Z, with single spaces, `-` or `'` between them.
- With `narrator`, at least one scene needs a `narration`, and no sentence may be longer than 300 characters.

A scene with `wave_pair` or `resultant_wave` can have two more fields, next to `template`:

| Field | Values | Meaning |
|---|---|---|
| `tone_hz` | 20 to 16000 | Real frequency of the waves, only for scenes about sound: the two waves are then heard. Needs `audio` |
| `change_sentence` | 1 to 50 | Number of the sentence with which the phase starts to change. Needs a voice. Without it the worker chooses |

**Open with a question.** The first or the second spoken sentence should be the question that the film answers. The
worker warns when it is not. Name a change in an earlier sentence and its result in the last one.

**Lengths.** Be generous, because a scene is cut to what its narration needs: spoken words divided by 2.6, plus 1 s,
plus 3 s in a scene with a tone. Plan at least 3 s for a wave scene and 5 s for the last one, and 7 s if its caveat is
long. "0.1 ms" is four words: zero point one milliseconds. When a text does not fit, the voice gets up to 6 % faster,
and then the scene gets longer; a warning names it. A scene without narration keeps its length. `duration_seconds` in
the brief stays the sum of the lengths you asked for, 5 to 90 s; the real ones are in `audio` in the state of the job.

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
| `narration_too_long` | With its narration the film would pass 90 s; names the scene to shorten. Comes before the render |
| `voice_failed`, `voice_timeout` | The voice did not work, took longer than `SPEECH_TIMEOUT_SECONDS`, or gave no sign of life for a quarter of that; see the log |
| `mix_failed` | The sound could not be put together, or it does not pass its checks, for example because hardly anybody speaks. Comes before the render and says what to change |
| `encode_failed` | FFmpeg failed |
| `qc_failed`, `qc_unreadable` | The film did not pass; `qc.json` says which check. Do not publish it |
| `interrupted_too_often` | The worker died or the disk ran full several times during this job |
| `internal_error`, `physics_mismatch`, `geometry_missing`, `text_too_small`, `brief_unreadable` | A defect in the worker or its files; see the log |

The voice speaks and the sound is mixed during `validating`. `progress.frames_total` changes once,
when the lengths of the scenes are fixed.

For a film with sound the state also has `audio`, from the moment its times are fixed:

- `voice`, `voice_model`, `music` (the mood), `music_seed`, `music_key`, `music_bpm`, `effects`, `tones_hz`
- `duration_seconds`: the real length of the film. `lufs`, `true_peak_dbtp`: measured in the
  finished file, `null` for a film that is silent on request
- `scenes`: for each scene `asked_seconds`, `seconds`, `speech_start`, `speech_end`, `speed`, and `spoken`, the
  narration as it was read, with all numbers in words

`/health` has `voice.state`: `pending` during the start, `available` or `unavailable`. With `unavailable`, briefs with
a narrator fail and all others render; the worker tries the voice again every five minutes while it has nothing to do.

## Advice for clients

- Retry a `POST` with the same `job_id` after a network error, and later after 429 or 507; that is safe.
- Poll once or twice a minute. Stop at `succeeded`, `failed` or `cancelled`.
- `warnings` matter: a fall-back to the CPU, texts that go by too fast, scenes that got longer, a film that got much shorter, an
  opening without a question, words that may be read wrongly and a voice that hardly stands out appear there.
