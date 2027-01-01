"""Puts voice, tones, effects and music together. Runs as a program of its own.

    python -m app.sound.mixer FOLDER    reads timeline.json and the spoken sentences, writes mix.wav, voice.wav, mix.json

Everything is set for the loudspeaker of a phone: the voice in front, the music below it and out of the way of its
consonants, nothing important below 200 Hz. Loudness is reached with one gain for the voice. A gain that moves, like the
dynamic mode of FFmpeg's loudnorm, would make a tone louder that the picture shows getting smaller.

In a film with little speech the quiet music in its pauses counts as part of the film and makes it too soft on average.
Then the music leads where nobody speaks for long, and steps back further in the short pauses.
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
UNDER_VOICE_LUFS, ALONE_LUFS = -30.0, -15.0  # of the music
# Music in the pauses, music where nobody speaks for a while, and decibels for all tones together: tried in this order
# until the film is loud enough.
_STEPS = (
    (-23.5, -20.0, 0), (-25.0, -18.0, 0), (-27.0, -16.5, 0), (-29.5, -15.0, 0), (-33.0, -14.0, 0), (-33.0, -12.5, 0),
    (-33.0, -12.5, -2), (-33.0, -12.5, -4), (-33.0, -12.5, -6), (-33.0, -12.5, -8),
)  # fmt: skip
NEAR_ENOUGH = 0.3
_LONG_PAUSE = 3.0
_SMALL_UNDER_VOICE_DB = -9.0  # of the effects; the pencil has the consonants' place in the spectrum
VOICE_TOP_LUFS = -12.0  # louder, the limiter would be heard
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
    return _even(deess(deess(voice), HISS_BAND, over_db=-24.0, most_db=6.0))


def _follow(x: Sound, ms: float) -> Sound:
    return np.sqrt(np.maximum(dsp.smooth(x**2, round(ms / 1000 * RATE) | 1), 1e-14))


S_BAND, HISS_BAND = (4800.0, 12_000.0), (7500.0, 12_500.0)


def deess(
    voice: Sound, band: tuple[float, float] = S_BAND, over_db: float = -17.0, ratio: float = 3.0, most_db: float = 9.0
) -> Sound:
    """Takes back the band of the S sounds, only while it is louder than `over_db` below the voice."""
    speech = _speech_level(voice)
    if not speech:
        return voice
    hiss = dsp.band(voice, *band, order=3)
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


def _bed(timeline: Timeline, piece: music.Piece, level: float, between: float, front: float | None) -> Sound:
    """The music at its level. `front` is None in a film without a voice, in which it leads all the time."""
    count = round(timeline.seconds * RATE)
    t = np.arange(0, count, RATE // 200) / RATE  # the level moves slowly, 200 values a second are enough
    wanted = np.full_like(t, between)
    if front is not None:
        for begin, end in _long_pauses(timeline):
            wanted += (front - between) * np.minimum(dsp.ramp(t, begin, 0.8), 1 - dsp.ramp(t, end - 0.6, 0.6))
        down = _pressed(t, _spoken(timeline), _DOWN, _UP)
        wanted += (UNDER_VOICE_LUFS - wanted) * down
    height = 10 ** ((wanted - level) / 20)
    for scene in timeline.scenes:
        if scene.tone:  # only the tone is to be heard here
            begin, end = scene.start, scene.start + scene.seconds
            height *= 1 - np.minimum(dsp.ramp(t, begin - 0.30, 0.30), 1 - dsp.ramp(t, end, 0.40))
    return piece.sound[:count] * np.interp(np.arange(count) / RATE, t, height)[:, None]


def _long_pauses(timeline: Timeline) -> list[tuple[float, float]]:
    """Where neither a voice nor a tone is heard for a while."""
    busy = [(begin, end + _HOLD) for begin, end in _spoken(timeline)]
    busy += [(scene.start, scene.start + scene.seconds) for scene in timeline.scenes if scene.tone]
    found, at = [], 0.0
    for begin, end in sorted([*busy, (timeline.seconds, timeline.seconds)]):
        if begin - at >= _LONG_PAUSE:
            found.append((at, begin))
        at = max(at, end)
    return found


def _spoken(timeline: Timeline) -> list[tuple[float, float]]:
    return [(s.start, s.end) for scene in timeline.scenes for s in scene.sentences]


def _pressed(t: Sound, spoken: Sequence[tuple[float, float]], falls: float, rises: float) -> Sound:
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
            down, np.minimum(dsp.ramp(t, begin - _AHEAD - falls, falls), 1 - dsp.ramp(t, end + _HOLD, rises))
        )
    return down


# --- everything ---------------------------------------------------------------------------------


def mix(folder: Path, timeline: Timeline) -> tuple[Sound, Sound, float | None, dict[str, str | int | float] | None]:
    """The film's sound, the voice alone as it is in it, the loudness it was set to, and what the music is."""
    count = round(timeline.seconds * RATE)
    end = 1 - dsp.ramp(np.arange(count) / RATE, timeline.seconds - 0.04, 0.035)
    voice = _voice(folder, timeline, count)
    spoken = bool(np.abs(voice).max(initial=0.0) > 0)
    sounding, highest = [scene for scene in timeline.scenes if scene.tone], tones.highest(timeline.scenes)
    tone = np.zeros(count)
    for scene in sounding:
        dsp.add(tone, tones.sound(scene, highest, 0.0 if spoken else tones.ALONE_LOUDER_DB), scene.start)
    small = effects.track(timeline.events, count, 0.0 if spoken else effects.ALONE_LOUDER_DB)
    down = _pressed(np.arange(count) / RATE, _spoken(timeline), 0.06, 0.20)
    small *= 10 ** (_SMALL_UNDER_VOICE_DB * down / 20)
    if timeline.opening_hum:
        dsp.add(small, tones.opening(min(scene.tone.hz for scene in sounding), timeline.opening_hum), 0.0)
    piece = about = None
    if timeline.music:
        piece = music.compose(timeline.seconds, timeline.lift, timeline.music_seed, timeline.music)
        about = {"mood": piece.mood, "key": piece.key, "bpm": piece.bpm, "seed": timeline.music_seed}
    level = dsp.loudness(piece.sound) if piece else 0.0

    def around(between: float, front: float | None, tone_db: float) -> Sound:
        """Everything but the voice."""
        bed = _bed(timeline, piece, level, between, front) if piece else np.zeros((count, 2))
        whole = (bed + (tone * dsp.gain(tone_db) + small)[:, None]) * end[:, None]
        # Only loud music has peaks that high. Tones are far below them.
        return np.stack([dsp.limit(side, CEILING_DB - 0.3) for side in whole.T], axis=1)

    if spoken:
        voice = polish(voice) * end
        best = None
        for number, (between, front, tone_db) in enumerate(_STEPS):
            if number and not (piece if tone_db == 0 else sounding):
                continue  # would change nothing
            rest = around(between, front, tone_db)
            found, miss = _set_voice(voice, rest)
            if best is None or abs(miss) < abs(best[0]):
                best = miss, rest, found
            if abs(miss) < NEAR_ENOUGH:
                break
        _, rest, voice = best
        return rest + voice[:, None], voice, TARGET_LUFS, about
    if not piece:  # a few tones and strokes: loud enough as they are, and no reason to shout
        return around(0.0, None, 0.0), voice, None, None
    lead = ALONE_LUFS  # the music leads
    for _ in range(8):
        sound = around(lead, None, 0.0)
        miss = TARGET_LUFS - dsp.loudness(sound)
        if abs(miss) < 0.05 or lead > TARGET_LUFS + 3:
            break
        lead += miss
    with_tone = sum(scene.seconds for scene in sounding) / timeline.seconds
    # Where tones fill most of a film, they set how loud it is.
    return sound, voice, TARGET_LUFS if with_tone < 0.5 or abs(miss) < NEAR_ENOUGH else None, about


def _set_voice(voice: Sound, rest: Sound) -> tuple[Sound, float]:
    """One gain for the voice and a limiter for its peaks, until the whole film has its loudness. Also says by how much it
    is still too soft."""
    own = dsp.loudness(voice)
    top, ceiling = dsp.gain(VOICE_TOP_LUFS - own), CEILING_DB - 0.3
    level, before = dsp.gain(TARGET_LUFS - own), None
    for _ in range(12):
        found = dsp.limit(voice * level, ceiling)
        whole = rest + found[:, None]
        over = dsp.true_peak(whole) - CEILING_DB
        miss = TARGET_LUFS - dsp.loudness(whole)
        stuck = before is not None and level == top and abs(miss - before) < 0.05
        if over <= 0 and (abs(miss) < 0.1 or stuck):
            break
        before = miss
        ceiling -= max(over, 0.0)
        level = min(level * dsp.gain(miss), top)
    return found, miss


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
