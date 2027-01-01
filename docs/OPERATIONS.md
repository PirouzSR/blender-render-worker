# Operations and troubleshooting

## Where things are

```text
/workspace/jobs/<job_id>/
  input.json           the brief as accepted
  manifest.json        state, warnings, error, artifacts with checksums
  worker.log           every step and all output of Blender and FFmpeg
  qc.json              every check with expected and actual value
  audio/               sentences, times and mix of a film with sound, see SOUND.md
  plan.json scene.blend layout.json   what Blender drew, and where the texts sit
  renders/<device>-…/  the frames
  exports/             final.mp4, thumbnail.png, captions.srt
/workspace/diagnostics/   test pictures and log of the last start
/workspace/.cache/        compiled shaders; may be deleted
```

The log of the container (JSON lines) holds starts, accepted and finished jobs.

## Routine

- **Space:** nothing is deleted automatically. Frames are the largest part; once a film is approved, its
  `renders/` folder can go. New jobs are refused below 5 GB free (`MIN_FREE_DISK_GB`).
- **Backup:** a snapshot or copy of the workspace is enough. What cannot be made again are `input.json` and
  `manifest.json`; `exports/` saves render time.
- **Restart:** possible at any time. The running job continues with the frames it has.
- **New token:** change it in the settings of the container and in every client.
- **Blender update:** version and checksum are next to each other in `worker/Dockerfile`; the source link in
  `THIRD_PARTY_NOTICES.md` has to follow. Stay on 5.2 LTS
  (supported until July 2028), and look at a test film: the fault under "Lost frames" is still open in 5.2.6.

## Troubleshooting

| What you see | Cause and remedy |
|---|---|
| TrueNAS: the app disappears right after installing | The first start failed. `sudo tail -n 50 /var/log/app_lifecycle.log` says why: often a missing folder, a used port or no NVIDIA driver |
| Restarts again and again, log says `WORKER_API_TOKEN …` | The token is missing, too short or still the text of the template |
| Log says `another worker already uses /workspace` | Two containers share the folder; stop one |
| Restarts again and again, log ends with `Permission denied: '/workspace/.worker.lock'`; or `/health` says `the workspace is not writable` | The user of the container (568 in the TrueNAS files) may not write to the mounted folder |
| `/health` says `only … GB free` | Waiting jobs stay in the queue and go on by themselves once there is enough space again |
| `/health` says `job …: its files cannot be written` | The disk is full or the job folder is read-only. The worker tries again every 30 s and goes on by itself |
| `/health` says `job …: the worker may not read …` | Some folder in `jobs/` belongs to another user. The other jobs run; give the user of the container access or move the folder away, then restart |
| 401 | Header is not exactly `Authorization: Bearer <token>` |
| 403 `not_approved` | `approval.state` is missing. That is intended; `REQUIRE_APPROVAL=false` turns it off |
| n8n cannot connect | `localhost` in the address, or SSRF protection is on in n8n: add the address to `N8N_SSRF_ALLOWED_IP_RANGES` |
| `render_failed` with `SIGKILL` | Out of memory: raise the limit or stop other apps |
| `render_failed` with `stalled` | No frame for 10 minutes; on a slow CPU raise `STALL_TIMEOUT_SECONDS` |
| `/health` says `the voice does not work` | `voice.detail` has the reason, `/workspace/diagnostics/worker.log` the details. Too little memory is likely: the voice needs about 0.8 GB while it speaks. The worker tries again every five minutes while it has nothing to do |
| `voice_timeout` | The processor is very slow or busy; raise `SPEECH_TIMEOUT_SECONDS`. A quarter of it without a sign of life also ends the voice |
| `mix_failed` with `loudness` | Too little is spoken for the length of the film. Say more, or shorten the scenes in which hardly anybody speaks |
| `mix_failed` or `qc_failed` with `tone_scene_…` | The tone does not have the height that the picture shows. This is a fault of the worker; please report it with `audio/timeline.json` |
| `voice_failed` | `worker.log` says why, in the lines with `[voice]`. The words of one scene may upset the model; change them |
| A word sounds wrong | Give it another spelling with `pronunciations`; `audio.scenes` shows how the text was read |
| `qc_failed: lost_frames` | See below |

### GPU

`/health` says what the start-up check found, `/workspace/diagnostics/worker.log` has the details. The commands use
the container name of the TrueNAS custom app; `sudo docker ps` shows yours.

1. Does the container see the card?

   ```bash
   sudo docker exec ix-render-worker-render-worker-1 nvidia-smi -L
   ```

   If not: is the driver installed, and does the container get the card (`reservations` in the YAML, or `--gpus all`)?
2. `libEGL_nvidia.so.0: cannot open shared object file`: the driver arrived without its graphics part. The
   variable `NVIDIA_DRIVER_CAPABILITIES` must be `all`, as the image sets it.
3. `killed by SIGSEGV` in the start-up check: the driver is there but gives Blender no graphics context. Check
   `ls -l /dev/nvidia*` on the host; `nvidia-modeset` may be missing until something creates it.
4. Until it works, `RENDER_DEVICE=cpu` saves the failed attempts. With `gpu` a job fails instead of
   falling back.

**Lost frames.** Blender 5.2.6 can write an empty picture without an error when a frame needs more than about
11 s on an NVIDIA card with OpenGL (Blender issue 168596). The worker checks each frame and tries again, and
QC looks for it a second time. Watch `seconds_per_frame`; if it comes near 8 s, set `RENDER_DEVICE=cpu`, or
lower `EEVEE_SAMPLES` in `scenes/render.py` and build your own image.
