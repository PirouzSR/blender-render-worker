# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a new minor version may change the API.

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
