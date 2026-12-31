"""Puts voice, tones, effects and music together. Runs as a program of its own.

    python -m app.sound.mixer FOLDER    reads timeline.json and the spoken sentences, writes mix.wav, voice.wav, mix.json

Everything is set for the loudspeaker of a phone: the voice in front, the music below it and out of the way of its
consonants, nothing important below 200 Hz. Loudness is reached with one gain for the whole film. A gain that moves, like the
dynamic mode of FFmpeg's loudnorm, would make a tone louder that the picture shows getting smaller.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from . import dsp, effects, music, tones
from .dsp import Sound
from .records import RATE, Mix, Timeline

TARGET_LUFS = -14.0
# The highest level between two samples. -1.5 is allowed in the finished file, the rest is for what the AAC encoder adds.
CEILING_DB = -2.3
UNDER_VOICE_LUFS, BETWEEN_LUFS, ALONE_LUFS = -30.0, -23.5, -15.0  # of the music
_CLOSED_GAP = 0.7  # pauses of the voice up to this length do not let the music up
_AHEAD, _DOWN, _HOLD, _UP = 0.05, 0.25, 0.15, 0.45  # the music is down before a word and comes back slowly after it


# --- voice --------------------------------------------------------------------------------------


def _voice(folder: Path, timeline: Timeline, count: int) -> Sound:
    said = [(s, dsp.read_wav(folder / s.file)) for scene in timeline.scenes for s in scene.sentences]
    if not said:
        return np.zeros(count)
    loud = [dsp.loudness(clip) for _, clip in said]
    middle = float(np.median(loud))
    track = np.zeros(count)
    for (sentence, clip), level in zip(said, loud, strict=True):
        # The model says some sentences louder than others, which a phone in a noisy place does not forgive.
        dsp.add(track, clip * dsp.gain(float(np.clip(middle - level, -4, 4))), sentence.start)
    return track


def polish(voice: Sound) -> Sound:
    """Clear on a small loudspeaker, without sharp S sounds. The level at the end is about that at the start."""
    clear = dsp.bell(3.0, 2800, 0.7)
    boxy = dsp.bell(-1.5, 350, 0.6)
    voice = dsp.shape(voice, lambda f: clear(f) * boxy(f) / np.sqrt(1 + (100 / np.maximum(f, 1e-3)) ** 6))
    return _even(deess(voice))


def _follow(x: Sound, ms: float) -> Sound:
    return np.sqrt(np.maximum(dsp.smooth(x**2, round(ms / 1000 * RATE) | 1), 1e-14))


S_BAND = (4800.0, 12_000.0)


def deess(voice: Sound, over_db: float = -17.0, ratio: float = 3.0, most_db: float = 9.0) -> Sound:
    """Takes back the band of the S sounds, only while it is louder than `over_db` below the voice."""
    speech = _speech_level(voice)
    if not speech:
        return voice
    hiss = dsp.band(voice, *S_BAND, order=3)
    above = 20 * np.log10(_follow(hiss, 5.0) / speech) - over_db
    back = np.minimum(np.maximum(above, 0) * (1 - 1 / ratio), most_db)
    return voice - hiss * (1 - 10 ** (-dsp.smooth(back, round(0.004 * RATE) | 1) / 20))


def _even(voice: Sound) -> Sound:
    """Half of what stands out above the middle level is taken back, within a word and not within a sound."""
    speech = _speech_level(voice)
    if not speech:
        return voice
    above = np.maximum(20 * np.log10(_follow(voice, 40.0) / speech), 0)
    return voice * 10 ** (-dsp.smooth(0.5 * above, round(0.030 * RATE) | 1) / 20)


def _speech_level(voice: Sound) -> float:
    """Root mean square of the parts that are not a pause."""
    if not len(voice):
        return 0.0
    level = dsp.levels(voice, 20.0)
    loud = level[level > level.max() - 30]
    return float(np.sqrt(np.mean(10 ** (loud / 10)))) if level.max() > -80 else 0.0


# --- music --------------------------------------------------------------------------------------


def _bed(timeline: Timeline, count: int, *, voice: bool) -> tuple[Sound, dict[str, str | int | float] | None]:
    if timeline.music is None:
        return np.zeros((count, 2)), None
    piece = music.compose(timeline.seconds, timeline.lift, timeline.music_seed, timeline.music)
    level = dsp.loudness(piece.sound)
    t = np.arange(0, count, RATE // 200) / RATE  # the level moves slowly, 200 values a second are enough
    if voice:
        down = _pressed(t, [(s.start, s.end) for scene in timeline.scenes for s in scene.sentences])
        wanted = BETWEEN_LUFS + (UNDER_VOICE_LUFS - BETWEEN_LUFS) * down
    else:
        wanted = np.full_like(t, ALONE_LUFS)
    height = 10 ** ((wanted - level) / 20)
    for scene in timeline.scenes:
        if scene.tone:  # only the tone is to be heard here
            begin, end = scene.start, scene.start + scene.seconds
            height *= 1 - np.minimum(dsp.ramp(t, begin - 0.30, 0.30), 1 - dsp.ramp(t, end, 0.40))
    curve = np.interp(np.arange(count) / RATE, t, height)
    about = {"mood": piece.mood, "key": piece.key, "bpm": piece.bpm, "seed": timeline.music_seed}
    return piece.sound[:count] * curve[:, None], about


def _pressed(t: Sound, spoken: Sequence[tuple[float, float]]) -> Sound:
    """1 while somebody speaks, 0 in the longer pauses."""
    joined: list[list[float]] = []
    for begin, end in spoken:
        if joined and begin - joined[-1][1] < _CLOSED_GAP:
            joined[-1][1] = end
        else:
            joined.append([begin, end])
    down = np.zeros_like(t)
    for begin, end in joined:
        down = np.maximum(
            down, np.minimum(dsp.ramp(t, begin - _AHEAD - _DOWN, _DOWN), 1 - dsp.ramp(t, end + _HOLD, _UP))
        )
    return down


# --- everything ---------------------------------------------------------------------------------


def mix(folder: Path, timeline: Timeline) -> tuple[Sound, Sound, float | None, dict[str, str | int | float] | None]:
    """The film's sound, the voice alone as it is in it, the loudness it was set to, and what the music is."""
    count = round(timeline.seconds * RATE)
    voice = _voice(folder, timeline, count)
    spoken = bool(np.abs(voice).max(initial=0.0) > 0)
    quiet = np.zeros(count)
    for scene in timeline.scenes:
        if scene.tone:
            dsp.add(quiet, tones.sound(scene, 0.0 if spoken else tones.ALONE_LOUDER_DB), scene.start)
    quiet += effects.track(timeline.events, count, 0.0 if spoken else effects.ALONE_LOUDER_DB)
    bed, about = _bed(timeline, count, voice=spoken)
    rest = bed + quiet[:, None]
    end = 1 - dsp.ramp(np.arange(count) / RATE, timeline.seconds - 0.04, 0.035)
    rest *= end[:, None]

    if spoken:
        voice = _set_voice(polish(voice) * end, rest)
        return rest + voice[:, None], voice, TARGET_LUFS, about
    if about:  # the music leads; what moves the level is only a limiter for its peaks
        for _ in range(6):
            sound = np.stack([dsp.limit(side, CEILING_DB - 0.3) for side in rest.T], axis=1)
            miss = TARGET_LUFS - dsp.loudness(sound)
            if abs(miss) < 0.05:
                break
            rest *= dsp.gain(miss)
        return sound, voice, TARGET_LUFS, about
    return rest, voice, None, about  # a few tones and strokes: loud enough as they are, and no reason to shout


def _set_voice(voice: Sound, rest: Sound) -> Sound:
    """One gain for the voice and a limiter for its peaks, until the whole film has its loudness."""
    level = dsp.gain(TARGET_LUFS - dsp.loudness(voice))
    ceiling = CEILING_DB - 0.3
    for _ in range(12):
        found = dsp.limit(voice * level, ceiling)
        whole = rest + found[:, None]
        over = dsp.true_peak(whole) - CEILING_DB
        miss = TARGET_LUFS - dsp.loudness(whole)
        if over <= 0 and abs(miss) < 0.1:
            break
        ceiling -= max(over, 0.0)
        level *= dsp.gain(miss)
    return found


def main(arguments: Sequence[str]) -> int:
    folder = Path(arguments[0])
    raw = (folder / "timeline.json").read_bytes()
    timeline = Timeline.model_validate_json(raw)
    sound, voice, target, about = mix(folder, timeline)
    if not np.isfinite(sound).all():
        raise RuntimeError("the mix has gaps that are no numbers")
    files = {}
    for name, x in (("mix.wav", sound), ("voice.wav", voice)):
        dsp.write_wav(folder / name, x)
        files[name] = hashlib.sha256((folder / name).read_bytes()).hexdigest()
    result = Mix(
        timeline_sha256=hashlib.sha256(raw).hexdigest(), files=files, lufs=round(dsp.loudness(sound), 2),
        true_peak_dbtp=round(dsp.true_peak(sound), 2), target_lufs=target, music=about,
    )  # fmt: skip
    part = folder / "mix.json.part"
    part.write_text(result.model_dump_json(indent=1) + "\n")
    part.replace(folder / "mix.json")
    print(f"MIXED {result.lufs} LUFS, {result.true_peak_dbtp} dBTP", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
