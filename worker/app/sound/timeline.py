"""Fixes the time of everything before the first picture is drawn, from the length of the spoken sentences.

The rules, in the order of their weight:

1. The first word comes within 0.3 s of the start of the film.
2. What a scene shows changes with the sentence that names the change, and the change is over before the last sentence of
   the scene starts. So the voice never states a result that the picture does not show yet.
3. In a scene with a tone, wave A sounds and shows alone first, then B joins, and before the last sentence there is a
   moment in which only the tone is heard.
4. A scene keeps the length that the brief asks for. When its text does not fit, the voice gets up to 6 % faster, and only
   then the scene gets longer.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from ..captions import Cue
from ..errors import JobError
from ..models import MAX_DURATION_SECONDS, ProductionBrief, TakeawayScene
from .records import Event, SceneText, SceneTimes, Sentence, Shape, Speech, Timeline, Tone
from .words import Word, sentences, spoken

FASTEST = 1.06
LEAD_FIRST, LEAD = 0.12, 0.30  # before the first word: of the film, of a later scene
GAP = 0.20  # between two sentences, on top of the few hundredths that a clip keeps
TAIL, TAIL_TONE, TAIL_FINAL = 0.35, 0.45, 1.0  # after the last word
SLACK = 0.08  # so much of the tail may be missing: not worth another speed or length
ALONE, JOINING, AFTER_JOIN = 0.75, 0.40, 0.10  # wave A alone, B comes in, then the voice
ALONE_FIRST = 1.0  # in the first scene the voice does not wait
GLIDE_LEAD, GLIDE_MIN, GLIDE_MAX = 0.10, 1.4, 4.0
SETTLE, LISTEN = 0.15, 0.65  # between the end of the change and the last sentence; the second one with a tone
CUE_STAYS = 1.2  # a caption after its last word, when no other follows
CUE_BRIDGE = 0.8  # shorter gaps between captions are closed
# scenes/lib/law.py and scenes/templates/takeaway.py; a test compares them.
HOLD = 0.22
POINT_FIRST, POINT_STEP, CAVEAT_EXTRA = 0.06, 0.10, 0.12

_CHANGE = re.compile(
    r"\b(becom|shift|slid|late|delay|grow|turn|mov|slip|apart|behind|drift|lag|rotat|increas|decreas|chang|swing)", re.I
)


@dataclass(frozen=True, slots=True)
class Placed:
    """Times inside one scene."""

    starts: tuple[float, ...]
    join: tuple[float, float] | None
    glide: tuple[float, float] | None
    end: float


def change_sentence(narration: str, chosen: int | None) -> int:
    """From 0. The author may name it; otherwise it is the first one that speaks of a change, or the last but one."""
    texts = sentences(narration)
    if chosen:
        return min(chosen, len(texts)) - 1
    found = (i for i, text in enumerate(texts[:-1]) if _CHANGE.search(text))
    return next(found, max(len(texts) - 2, 0))


def arrange(shape: Shape, lengths: Sequence[float], spare: float = 0.0) -> Placed:
    """The tightest order that follows the rules, or with `spare` seconds shared out where they help."""
    count, tone = len(lengths), shape.tone
    listens = tone and count > 1
    listen = LISTEN if listens else SETTLE
    gap, lead = GAP, LEAD_FIRST if shape.first else LEAD
    if spare > 0:
        if listens:
            more = min(0.35 * spare, 0.6)
            listen, spare = listen + more, spare - more
        if count > 1:
            more = min(0.3 * spare / (count - 1), 0.25)
            gap, spare = gap + more, spare - more * (count - 1)
        if not shape.first:
            lead += min(0.15 * spare, 0.3)
    join = None
    if tone:
        alone = ALONE_FIRST if shape.first else ALONE
        join = (alone, alone + JOINING)
        lead = lead if shape.first else join[1] + AFTER_JOIN

    starts, glide, at = [], None, lead
    for number, length in enumerate(lengths):
        if number and number == count - 1:
            if glide:
                at = max(at, glide[1] + listen)
            elif listens:
                at += listen - gap
        starts.append(at)
        if number == shape.change:
            begin = max(at + GLIDE_LEAD, join[1] + AFTER_JOIN if join else 0.0)
            if number == count - 1:  # a single sentence names the change and its result
                change = 0.75 * length
            else:
                last = count - 2
                change = at + sum(lengths[number : last + 1]) + (last - number) * gap - begin
            glide = (begin, begin + min(max(change, GLIDE_MIN), GLIDE_MAX))
        at += length + gap
    end = at - gap if lengths else at
    if glide:
        end = max(end, glide[1] + SETTLE)
    return Placed(tuple(starts), join, glide, end + (TAIL_FINAL if shape.final else TAIL_TONE if tone else TAIL))


def speed_for(shape: Shape, lengths: Sequence[float]) -> float:
    """1 when the scene is long enough, else as much faster as needed and allowed."""
    speech = sum(lengths)
    missing = arrange(shape, lengths).end - shape.seconds - SLACK
    if missing <= 0 or not speech:
        return 1.0
    return min(speech / max(speech - missing, 0.01), FASTEST)


def shapes(brief: ProductionBrief) -> list[Shape]:
    found = []
    for number, scene in enumerate(brief.scenes):
        params, change = scene.params, None
        if not isinstance(scene, TakeawayScene) and params.phase_start_deg != params.phase_end_deg:
            change = change_sentence(scene.narration, scene.change_sentence) if scene.narration else 0
        shape = Shape(
            seconds=scene.duration_seconds, first=number == 0, final=number == len(brief.scenes) - 1,
            tone=not isinstance(scene, TakeawayScene) and scene.tone_hz is not None, change=change,
        )  # fmt: skip
        found.append(shape)
    return found


def _silent(shape: Shape, seconds: float, fps: int) -> Placed:
    """Without a voice the phase rests, changes and rests as in a film without sound."""
    span = seconds - 1 / fps
    join = (ALONE_FIRST, ALONE_FIRST + JOINING) if shape.tone else None
    glide = None
    if shape.change is not None:
        glide = (HOLD * span, (1 - HOLD) * span)
        if join and glide[0] < join[1]:
            glide = (join[1], max(glide[1], join[1] + 0.5))
    return Placed((), join, glide, seconds)


def build(
    brief: ProductionBrief, texts: Sequence[SceneText], speech: Speech | None, silent_cues: Sequence[Cue],
    speech_sha256: str | None, music: str | None, music_seed: int,
) -> Timeline:  # fmt: skip
    fps, warnings, needs = brief.fps, [], []
    said = {scene.scene: scene for scene in speech.scenes} if speech else {}
    written = {scene.scene: scene for scene in texts}
    forms = shapes(brief)
    counts = [last - first + 1 for first, last in brief.scene_frames()]
    for number, shape in enumerate(forms):
        if number + 1 in said:
            need = arrange(shape, [clip.seconds for clip in said[number + 1].clips]).end
            if need > max(counts[number] / fps, shape.seconds) + SLACK + 1e-3:
                counts[number] = math.ceil(need * fps - 1e-6)
                needs.append((need - shape.seconds, number + 1, counts[number] / fps, shape.seconds))
    if sum(counts) / fps > MAX_DURATION_SECONDS + 1e-6:
        _, scene, need, asked = max(needs)
        raise JobError(
            "narration_too_long",
            f"with its narration the film would last {sum(counts) / fps:.1f} s, and {MAX_DURATION_SECONDS} s are "
            f"allowed; the text of scene {scene} needs {need:.1f} s instead of {asked:g} s",
        )
    for _, scene, need, asked in needs:
        warnings.append(
            f"scene {scene} lasts {need:.1f} s instead of {asked:g} s, because its narration needs the time"
        )

    frames, scenes, cues, first = [], [], [], 1
    for number, (scene, shape, count) in enumerate(zip(brief.scenes, forms, counts, strict=True), 1):
        frames.append((first, first + count - 1))
        start, seconds = (first - 1) / fps, count / fps
        first += count
        spoken_scene, lines = said.get(number), []
        if spoken_scene:
            lengths = [clip.seconds for clip in spoken_scene.clips]
            placed = arrange(shape, lengths, seconds - arrange(shape, lengths).end)
            for text, clip, at in zip(written[number].sentences, spoken_scene.clips, placed.starts, strict=True):
                begin = start + at
                spoken_text = spoken(Word(*word) for word in text.words)
                lines.append(
                    Sentence(
                        text=text.caption, spoken=spoken_text, start=begin, end=begin + clip.seconds, file=clip.file
                    )
                )
                marks = [*clip.marks, clip.seconds]
                cues += [
                    Cue(begin + a, begin + b, block)
                    for a, b, block in zip(marks, marks[1:], text.captions, strict=False)
                ]
        else:
            placed = _silent(shape, seconds, fps)
        tone = None
        if shape.tone:
            wave = scene.params
            tone = Tone(
                hz=scene.tone_hz, a=wave.amplitude_a, b=wave.amplitude_b, phase_start_deg=wave.phase_start_deg,
                phase_end_deg=wave.phase_end_deg,
            )  # fmt: skip
        times = SceneTimes(
            scene=number, start=start, asked_seconds=scene.duration_seconds, seconds=seconds,
            speed=spoken_scene.speed if spoken_scene else None, join=placed.join, glide=placed.glide, tone=tone,
            sentences=lines,
        )  # fmt: skip
        scenes.append(times)
    cues = list(silent_cues) if speech is None else _hold(cues, scenes)
    return Timeline(
        brief_sha256=brief.fingerprint(), speech_sha256=speech_sha256, warnings=warnings, fps=fps, frames=frames, scenes=scenes, cues=cues,
        events=events(brief, scenes, frames) if brief.audio and brief.audio.effects else [],
        lift=lift(scenes), music=music, music_seed=music_seed,
    )  # fmt: skip


def _hold(cues: list[Cue], scenes: list[SceneTimes]) -> list[Cue]:
    """A caption stays until the next one if that comes soon, else a moment longer than its words, never into the next
    scene."""
    held = []
    for cue, following in zip(cues, [*cues[1:], None], strict=True):
        scene = next(s for s in reversed(scenes) if s.start <= cue.start + 1e-6)
        end = min(cue.end + CUE_STAYS, scene.start + scene.seconds)
        if following and following.start - cue.end < CUE_STAYS:
            end = following.start if following.start - cue.end < CUE_BRIDGE else min(end, following.start)
        held.append(Cue(cue.start, max(end, cue.start), cue.lines))
    return held


def events(brief: ProductionBrief, scenes: list[SceneTimes], frames: list[tuple[int, int]]) -> list[Event]:
    """Small sounds for things that happen in the picture. A tone speaks for itself, so its scene gets none."""
    found = [Event(at=0.03, kind="stroke")]
    for scene, times, (first, last) in zip(brief.scenes, scenes, frames, strict=True):
        if times.scene > 1 and not times.tone:
            found.append(Event(at=times.start - 0.2, kind="page"))
        if times.glide and not times.tone:
            found.append(Event(at=times.start + times.glide[1], kind="hit"))
        if isinstance(scene, TakeawayScene):
            points = len(scene.params.points)
            shares = [(POINT_FIRST + POINT_STEP * i, "tick") for i in range(points)]
            if scene.params.caveat:
                shares.append((CAVEAT_EXTRA + POINT_STEP * points, "marker"))
            for share, kind in shares:
                frame = first + round(share * (last - first + 1))
                found.append(Event(at=(frame - 1) / brief.fps + 0.08, kind=kind))  # the fade makes it visible by then
    return sorted(found, key=lambda event: event.at)


def lift(scenes: list[SceneTimes]) -> float:
    """The moment that the film works towards: the last change, when it comes late and the music may be heard there, else
    the start of the last part."""
    end = scenes[-1].start + scenes[-1].seconds
    changes = [s.start + s.glide[1] for s in scenes if s.glide and not s.tone]
    if changes and changes[-1] > 0.5 * end:
        return changes[-1]
    parts = [s.start for s in scenes if not s.tone and s.start > 0]
    return parts[-1] if parts else 0.6 * end
