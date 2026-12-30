# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a new minor version may change the API.

## 0.2.0

A new look: ink on squared paper.

- Dark ink on pale green paper with a fine grid instead of bright lines on black. The colours, line widths and sizes
  are in `scenes/lib/style.py`.
- The area between a wave and its axis is hatched. The lines of wave A rise to the right, those of wave B fall, so the
  two differ without any colour. The hatching belongs to the paper: it stands still, and the moving curve covers and
  uncovers it. It leaves texts free. The check before the first frame measures all of this.
- The sum is the thickest line and has no area. Yellow is used once per picture and never for letters.
- Sofia Sans replaces Inter, on screen and in the captions. The font files are now part of the repository and lie in
  the image under `/opt/render-worker/fonts`, the new default of `FONTS_DIR`. About a tenth more letters fit into a
  line, so line breaks can differ from 0.1.0.
- A number is no longer separated from its unit at the end of a line.
- The quality check recognises an empty picture by its missing contrast, which also works on a bright background.
- Rendering on an NVIDIA card is confirmed on real hardware, with version 0.1.0 on 2026-12-30: the 28 s example in
  1080 x 1920 took 206 s with EEVEE, 0.246 s per frame. Version 0.2.0 has not been timed on a card yet.

The API and the format of a brief are the same as in 0.1.0. A film made with 0.2.0 does not match one made with 0.1.0,
and a job that an update interrupts starts over in the new look.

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
