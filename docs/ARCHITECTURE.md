# Architecture

How a job runs, and the reasons behind the main decisions.

## Flow of a job

1. The API checks token, size, schema, approval and characters, and writes `input.json` and `manifest.json`.
   Only then does it answer 202.
2. One render thread takes jobs in order. The voice, Blender, the mixer and FFmpeg run as separate processes with
   fixed argument lists and time limits.
3. If the brief has `audio`, the voice speaks first, and the lengths of the sentences fix all times. Then the sound is
   mixed and checked; see [sound](SOUND.md).
4. Blender builds the scene from `plan.json`, which holds only validated numbers and texts. Before the first
   frame, it measures its own scene: do the curves follow the wave equation to half a pixel, does the
   hatching stand still, end at the curve and spare the texts, are all texts inside the safe area, large enough and
   free of each other?
5. FFmpeg burns in the captions and encodes H.264 with the mixed sound, or with a silent sound track.
6. QC inspects the finished file like a platform would, and decodes every frame. Only a film that passes
   everything is `succeeded`. It also listens: loudness, peaks, every sentence, every tone.

All state is in the job folder. After a crash or restart the worker reads it, puts unfinished jobs back into the
queue and keeps complete frames. On the fourth crash in the same job it gives up on that job.

## Decisions

| Decision | Reason |
|---|---|
| Blender 5.2 LTS, pinned by checksum | Supported until July 2028; no other release is |
| EEVEE with OpenGL on the GPU, Cycles on the CPU | Without a graphics card EEVEE is many times slower than Cycles. All materials only emit light, so both draw the same picture; a test compares them |
| Only NVIDIA's driver may answer on the GPU path | Otherwise a broken setup becomes a software renderer that nobody notices |
| One render at a time | Graphics memory is often small and shared with other apps, such as media servers |
| Speech before the picture | The picture can follow the voice; a voice cannot follow a picture without sounding rushed |
| The voice is a program of its own | A fault in the model or in espeak-ng ends that program and not the worker |
| Music composed by code | No licence, no claims, no two films alike, and it can lift where the film does |
| JSON files instead of a database | One worker and few jobs; people can read them, and a snapshot of the folder is a full backup |
| `/health` needs the token too | It reveals versions and job names. Docker's health check runs inside the container and knows the token |
| Approval is checked by the worker | A client that forgets to ask a person gets a refusal instead of hours of rendering. It is a safeguard against mistakes, not a proof |
| The API serves no files | Clients read them from the shared folder, so the API stays small |
| Texts stay in x 120–780 (888 in the upper part), y 288–1248 | The area that the ad templates of YouTube, TikTok and Instagram all leave free. No platform publishes figures for normal posts |

## Security

- **Untrusted input.** The briefs may come from a language model. Every field is typed and bounded, unknown fields are
  refused, and no field becomes a path, a command, Blender Python or an FFmpeg argument. Paths come from the
  checked `job_id` only.
- **No network.** Nothing in the container needs one to make a film. The library that runs the voice reports usage to
  its maker by default; the image and the code both turn that off.
- **Token.** At least 32 characters, no default; the worker refuses to start with a placeholder. It is not
  passed to Blender or FFmpeg and not logged.
- **Container.** Not root (user 1001, or any other you choose), no capabilities, no new privileges, no Docker socket,
  one mounted folder.

Remaining risks:

- The API speaks plain HTTP, so the token crosses your network unencrypted. If you do not trust every device in
  it, let client and worker share a Docker network, as in the [TrueNAS guide](TRUENAS.md#call-it-from-n8n), or
  put a reverse proxy with HTTPS in front.
- The worker believes the field `approval`. If the author of a brief can write it, for example a language model,
  nothing proves that a person agreed; see [approval](API.md#approval).
- Whoever has the token can fill the queue; limits on queue, duration and disk space bound the damage.
- The container shares the kernel and the graphics driver with the host. A container is not a strong boundary.
- Debian packages are taken as they are on the day of the build. Rebuild now and then for security fixes.
