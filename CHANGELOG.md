# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a new minor version may change the API.

## 0.3.0

Sound: a voice, music, tones and effects, made for the loudspeaker of a phone. [How it works](docs/SOUND.md).

- New in the brief: `audio` with `voice`, `music`, `effects`, `tighten`, `key_scene` and `pronunciations`. `"audio": {}`
  turns everything on. A brief without `audio` gives the same silent film as 0.2.0.
- A narrator speaks the `narration` of the scenes: Kokoro-82M with the voice af_heart, on the processor and without a
  network. Numbers, units and signs become words; signs and units without a rule are refused with `unspeakable_text`, and
  doubtful words become a warning.
- The picture follows the voice. The first curves are drawn, captions and the points of a list appear with their words,
  and a change is over before the voice names its result. A scene ends soon after its last word, and one whose text does
  not fit gets longer, with a warning; `audio.scenes` in the state of a job has the real lengths.
- `tone_hz` in a wave scene makes the two waves audible, calculated from the phase and the heights in the picture.
  `change_sentence` names the sentence with which the phase starts to change.
- Music is composed for each film from its `job_id`, in one of six moods. No recordings and no samples are used.
- The mix has -14 LUFS and at most -1.5 dBTP. It is checked before the render, and the finished file again: loudness,
  peaks, every sentence and every tone.
- `/health` has `voice`; the state of a job has `audio`; `qc.json` has `warnings`, `lufs` and `true_peak_dbtp`; the
  timeline of a film with sound is a new artifact. New errors: `narration_too_long`, `voice_failed`, `voice_timeout`,
  `mix_failed`. New setting: `SPEECH_TIMEOUT_SECONDS`.
- The image is about 350 MB larger to download and 450 MB larger on disk: the voice, onnxruntime, NumPy and espeak-ng.
- 0.2.0 cannot show the state of jobs that 0.3.0 made, should you go back.

Known limits: one voice, in English. The quality check cannot hear whether a word is pronounced well. The time for voice
and mix on a real server has not been measured yet.

## 0.2.0

A new look: ink on squared paper.

- Dark ink on pale green paper with a fine grid instead of bright lines on black. The colours, line widths and sizes
  are in `scenes/lib/style.py`.
- The area between a wave and its axis is hatched. The lines of wave A rise to the right, those of wave B fall, so the
  two differ without any colour. The hatching belongs to the paper: it stands still, and the moving curve covers and
  uncovers it. It leaves texts free. The check before the first frame measures all of this. In `resultant_wave` the
  line of a low wave covers its own hatching; amplitudes from about 0.35 show it clearly.
- The sum is the thickest line and has no area. Yellow is used once per picture and never for letters.
- Sofia Sans replaces Inter, on screen and in the captions. The font files are now part of the repository and lie in
  the image under `/opt/render-worker/fonts`, the new default of `FONTS_DIR`. About a tenth more letters fit into a
  line, so line breaks can differ from 0.1.0.
- Sofia Sans has fewer letters than Inter. Some briefs that 0.1.0 accepted are now refused with
  `unsupported_characters`, also because of their captions. The likeliest signs are raised and lowered plus and minus,
  as in s⁻¹, a raised n, the prime marks ′ and ″, ⇒, ℓ, ✓ and ϕ. The other Greek letters, ², ³, ¹, °, µ, × and the minus
  sign work.
- The other kinds of spaces and the hyphens U+2010 and U+2011 are drawn as the normal ones.
- In all texts except the captions, a number stays on the same line as its groups of three digits and a short unit: up
  to three letters, °C or %.
- The quality check recognises an empty picture by its missing contrast, which also works on a bright background.
- Rendering on an NVIDIA card is confirmed on real hardware, with version 0.1.0 on 2026-12-30: the 28 s example in
  1080 x 1920 took 206 s with EEVEE, 0.246 s per frame. Version 0.2.0 has not been timed on a card yet.
- The custom app was installed on a real TrueNAS system, with version 0.1.0. The catalog app has not been tried yet.
- `worker_version` in the state of a job names the version that made the film, also when an update came in between.

Apart from the letters above, the API and the format of a brief are the same as in 0.1.0. A film made with 0.2.0 does
not match one made with 0.1.0, and a job that an update interrupts starts over in the new look.

## 0.1.0

First public version.

- Private HTTP API that accepts a brief in JSON, with a queue that survives restarts.
- Scene templates `wave_pair`, `resultant_wave` and `takeaway`, drawn by Blender 5.2.6 LTS.
- Burned-in captions, H.264 encoding, thumbnail and a subtitle file.
- Quality check of every finished film.
- Rendering on the CPU. Rendering on NVIDIA cards is included but not yet confirmed on real hardware.
- Files for TrueNAS: a custom app and an app in the format of the official catalog. Not yet tried on a real system.

Known limits: the sound track is silent, and the safe areas for text come from the advertising templates of the
platforms, which publish no figures for normal posts.
