# Assets

Everything on screen is drawn by the code in `scenes/`, and music, tones and effects are calculated by the code in
`worker/app/sound/`. Only two things come from outside: the font Sofia Sans in `fonts/`, and the voice, which
`worker/Dockerfile` downloads. Both lie in the image together with their licences.

Rules:

- Open an issue before you add a file, so that its source and licence can be checked first.
- Every asset has an entry in `manifest.json`: source, author, licence, checksum, date.
- Accepted licences are listed in `scripts/validate_assets.py`. A new one is a decision, not a fix for a red test.
- Renders, videos and other large media do not belong in Git.

Check: `python scripts/validate_assets.py` (also runs in CI).
