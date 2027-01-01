"""Fixes the time of everything before the first picture is drawn, from the length of the spoken sentences.

The rules, in the order of their weight:

1. The first word comes within 0.3 s of the start of the film.
2. What a scene shows changes with the sentence that names the change, and the change is over before the last sentence of
   the scene starts. So the voice never states a result that the picture does not show yet. Only when nothing but the
   last sentence names the change, it happens inside that sentence.
3. In a scene with a tone, wave A sounds and shows alone first, then B joins. The change starts with the last words of
   its sentence and goes on while nobody speaks, because it has to be heard.
4. A scene lasts as long as its narration needs, and at most as long as the brief asks for. When the text does not fit,
   the voice gets up to 6 % faster, and only then the scene gets longer.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from ..captions import Cue
from ..errors import JobError
from ..models import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, ProductionBrief, ResultantWaveScene, TakeawayScene
from .records import Event, SceneText, SceneTimes, Sentence, Shape, Speech, Timeline, Tone
from .words import Word, sentences, spoken

FASTEST = 1.06
LEAD_FIRST, LEAD = 0.12, 0.30  # before the first word: of the film, of a later scene
# Room for the first pencil stroke. A film about sound starts with its sound as well, which stops when the voice begins.
OPENING = 0.24
GAP = 0.20  # between two sentences, on top of the few hundredths that a clip keeps
TAIL, TAIL_TONE, TAIL_FINAL = 0.35, 0.45, 1.0  # after the last word
REST, REST_FINAL = 0.30, 0.50  # what a scene keeps of the time that it does not need
SLACK = 0.08  # so much of the tail may be missing: not worth another speed or length
ALONE, JOINING, AFTER_JOIN = 0.75, 0.40, 0.10  # wave A alone, B comes in, then the voice
HEAR_BOTH = 0.80  # instead of AFTER_JOIN when nothing else happens in a scene with a tone
ALONE_FIRST = 1.0  # in the first scene the voice does not wait
JOIN_WITH_VOICE = 0.60
GLIDE_LEAD, GLIDE_MIN, GLIDE_MAX = 0.10, 1.4, 4.0
SETTLE = 0.15  # between the end of the change and the last sentence
TONE_BEFORE, TONE_AFTER = 0.60, 1.05  # the change of a tone, around the end of its sentence
LISTEN = 0.50  # then its result alone
DRAW = (-0.1, 0.7)  # the first picture is not empty
READ_MIN, READ_CHARACTERS = 1.5, 17.0  # seconds for the last thing that appears, characters per second
CUE_STAYS = 1.2  # a caption after its last word, when no other follows
CUE_BLINK = 0.4  # so short a moment without a caption looks like a fault
# scenes/lib/law.py and scenes/templates/takeaway.py; a test compares them.
HOLD = 0.22
POINT_FIRST, POINT_STEP, CAVEAT_EXTRA = 0.06, 0.10, 0.12

_CHANGE = re.compile(
    r"\b(becom|shift|slid|late|delay|grow|turn|mov|slip|apart|behind|drift|lag|rotat|increas|decreas|chang|swing)", re.I
)
_WAVE_B = re.compile(r"\bB\b")
_BOTH = re.compile(r"\b(both|two|waves|copy|copies|them|sum|together|pair)\b", re.I)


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
    found = (i for i, text in enumerate(texts) if _CHANGE.search(text))
    return next(found, max(len(texts) - 2, 0))


def join_sentence(narration: str, change: int | None) -> int | None:
    """The sentence that introduces wave B, from 0, when nothing before it speaks of two waves."""
    texts = sentences(narration)
    named = next((i for i, text in enumerate(texts) if _WAVE_B.search(text)), None)
    if not named or any(_BOTH.search(text) for text in texts[:named]) or (change is not None and change < named):
        return None
    return named


def arrange(shape: Shape, lengths: Sequence[float], spare: float = 0.0) -> Placed:
    """The tightest order that follows the rules, or with `spare` seconds shared out where they help."""
    count, tone = len(lengths), shape.tone
    listen, gap, lead = LISTEN if tone else SETTLE, GAP, shape.lead
    if spare > 0:
        if tone:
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
        if not shape.first:
            lead = join[1] + (HEAR_BOTH if shape.change is None else AFTER_JOIN)

    starts, glide, at = [], None, lead
    for number, length in enumerate(lengths):
        last = number == count - 1
        if glide and (last or tone):
            at = max(at, glide[1] + listen)
        starts.append(at)
        if number == shape.join and not tone:
            join = (at, at + JOIN_WITH_VOICE)
        if number == shape.change:
            begin = max(at + GLIDE_LEAD, join[1] + AFTER_JOIN * tone if join else 0.0)
            if tone:
                begin = max(begin, at + length - TONE_BEFORE)
                glide = (begin, max(at + length + TONE_AFTER, begin + GLIDE_MIN))
            else:
                # Inside its own sentence when that is the last one, else until the last one starts.
                words = lengths[number : max(count - 1, number + 1)]
                change = at + sum(words) + (len(words) - 1) * gap - begin - 0.15 * length * last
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


def has_opening_hum(brief: ProductionBrief) -> bool:
    """A film about sound that does not begin with a tone anyway."""
    tones = [getattr(scene, "tone_hz", None) for scene in brief.scenes]
    return bool(brief.narrated and brief.audio.effects and any(tones) and not tones[0])


def shapes(brief: ProductionBrief) -> list[Shape]:
    found, met_waves = [], False
    for number, scene in enumerate(brief.scenes):
        params, change, join = scene.params, None, None
        if not isinstance(scene, TakeawayScene):
            if params.phase_start_deg != params.phase_end_deg:
                change = change_sentence(scene.narration, scene.change_sentence) if scene.narration else 0
            if scene.narration and brief.narrated and not met_waves:
                join = join_sentence(scene.narration, change)
            met_waves = True
        lead = LEAD if number else OPENING if brief.audio and brief.audio.effects else LEAD_FIRST
        shape = Shape(
            seconds=scene.duration_seconds, lead=lead, first=number == 0, final=number == len(brief.scenes) - 1,
            tone=not isinstance(scene, TakeawayScene) and scene.tone_hz is not None, change=change, join=join,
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


def arrivals(scene: TakeawayScene, placed: Placed, lengths: Sequence[float]) -> list[float]:
    """The points and the caveat appear while the voice speaks: each with its own sentence when there are as many, else
    evenly until the last sentence starts."""
    count = len(scene.params.points) + bool(scene.params.caveat)
    starts = placed.starts
    if len(starts) == count:
        return list(starts)
    if len(starts) == count + 1:  # one sentence leads to them
        return list(starts[1:])
    first = starts[0] + 0.1
    last = starts[-1] if len(starts) > 1 else starts[0] + 0.6 * lengths[0]
    step = max((last - first) / max(count - 1, 1), 0.3)
    return [first + step * i for i in range(count)]


def _need(scene, shape: Shape, lengths: Sequence[float]) -> float:
    placed = arrange(shape, lengths)
    if not isinstance(scene, TakeawayScene):
        return placed.end
    last = scene.params.caveat or scene.params.points[-1]
    return max(placed.end, arrivals(scene, placed, lengths)[-1] + max(READ_MIN, len(last) / READ_CHARACTERS))


def _frame_counts(brief: ProductionBrief, forms: Sequence[Shape], said: dict) -> tuple[list[int], list[str]]:
    """How many pictures every scene gets, and what the author should know about that."""
    fps, needs = brief.fps, []
    counts = [last - first + 1 for first, last in brief.scene_frames()]
    for number, (scene, shape) in enumerate(zip(brief.scenes, forms, strict=True)):
        if number + 1 not in said:
            continue
        need = _need(scene, shape, [clip.seconds for clip in said[number + 1].clips])
        if need > max(counts[number] / fps, shape.seconds) + SLACK + 1e-3:
            counts[number] = math.ceil(need * fps - 1e-6)
            needs.append((need - shape.seconds, number + 1, counts[number] / fps, shape.seconds))
        elif brief.audio.tighten:
            rest = REST_FINAL if shape.final else REST
            counts[number] = min(counts[number], math.ceil((need + rest) * fps))
    counts[-1] += max(math.ceil(MIN_DURATION_SECONDS * fps) - sum(counts), 0)
    if sum(counts) / fps > MAX_DURATION_SECONDS + 1e-6:
        _, scene, need, asked = max(needs)
        raise JobError(
            "narration_too_long",
            f"with its narration the film would last {sum(counts) / fps:.1f} s, and {MAX_DURATION_SECONDS} s are "
            f"allowed; the text of scene {scene} needs {need:.1f} s instead of {asked:g} s",
        )
    warnings = [
        f"scene {scene} lasts {need:.1f} s instead of {asked:g} s, because its narration needs the time"
        for _, scene, need, asked in needs
    ]
    if sum(counts) / fps < 0.75 * brief.duration_seconds:
        warnings.append(
            f"the film lasts {sum(counts) / fps:.1f} s instead of {brief.duration_seconds:g} s, because its narration "
            "needs no more"
        )
    return counts, warnings


def build(
    brief: ProductionBrief, texts: Sequence[SceneText], speech: Speech | None, silent_cues: Sequence[Cue],
    speech_sha256: str | None, music: str | None, music_seed: int,
) -> Timeline:  # fmt: skip
    fps = brief.fps
    said = {scene.scene: scene for scene in speech.scenes} if speech else {}
    written = {scene.scene: scene for scene in texts}
    forms = shapes(brief)
    counts, warnings = _frame_counts(brief, forms, said)
    if texts and not any(sentence.caption.rstrip("\"”’')").endswith("?") for sentence in _opening(texts)):
        warnings.append("the film does not open with a question; the first or second sentence should be one")

    frames, scenes, cues, first = [], [], [], 1
    for number, (scene, shape, count) in enumerate(zip(brief.scenes, forms, counts, strict=True), 1):
        frames.append((first, first + count - 1))
        start, seconds = (first - 1) / fps, count / fps
        first += count
        spoken_scene, lines, arrive = said.get(number), [], None
        takeaway = isinstance(scene, TakeawayScene)
        if spoken_scene:
            lengths = [clip.seconds for clip in spoken_scene.clips]
            placed = arrange(shape, lengths, seconds - _need(scene, shape, lengths))
            arrive = arrivals(scene, placed, lengths) if takeaway else None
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
            speed=spoken_scene.speed if spoken_scene else None, draw=None if takeaway or number > 1 else DRAW,
            join=placed.join, glide=placed.glide, arrivals=arrive, tone=tone, sentences=lines,
        )  # fmt: skip
        scenes.append(times)
    cues = list(silent_cues) if speech is None else _hold(cues, scenes)
    return Timeline(
        brief_sha256=brief.fingerprint(), speech_sha256=speech_sha256, warnings=warnings, fps=fps, frames=frames, scenes=scenes, cues=cues,
        events=events(brief, scenes, frames) if brief.audio and brief.audio.effects else [],
        lift=lift(brief, scenes), opening_hum=OPENING if has_opening_hum(brief) else None, music=music, music_seed=music_seed,
    )  # fmt: skip


def _opening(texts: Sequence[SceneText]):
    """The first two sentences of the film."""
    return [sentence for scene in texts for sentence in scene.sentences][:2]


def _hold(cues: list[Cue], scenes: list[SceneTimes]) -> list[Cue]:
    """A caption stays until the next one if that comes soon, else a moment longer than its words, never into the next
    scene."""
    held = []
    for cue, following in zip(cues, [*cues[1:], None], strict=True):
        scene = next(s for s in reversed(scenes) if s.start <= cue.start + 1e-6)
        end = cue.end + CUE_STAYS
        if following and following.start < end + CUE_BLINK:
            end = following.start
        end = min(end, scene.start + scene.seconds)
        held.append(Cue(cue.start, max(end, cue.start), cue.lines))
    return held


def events(brief: ProductionBrief, scenes: list[SceneTimes], frames: list[tuple[int, int]]) -> list[Event]:
    """Small sounds for things that happen in the picture. A tone speaks for itself, so its scene gets none."""
    found = [Event(at=0.0, kind="stroke")]
    for scene, times, (first, last) in zip(brief.scenes, scenes, frames, strict=True):
        if times.scene > 1 and not times.tone:
            found.append(Event(at=times.start - 0.2, kind="page"))
        if times.glide and not times.tone:
            found.append(Event(at=times.start + times.glide[1], kind="hit"))
        if isinstance(scene, TakeawayScene):
            points, caveat = len(scene.params.points), scene.params.caveat
            if times.arrivals:
                starts = [first + math.ceil(at * brief.fps - 1e-6) for at in times.arrivals]
            else:
                shares = [POINT_FIRST + POINT_STEP * i for i in range(points)]
                shares += [CAVEAT_EXTRA + POINT_STEP * points] if caveat else []
                starts = [first + round(share * (last - first + 1)) for share in shares]
            for number, frame in enumerate(starts):
                # The fade makes it visible by then.
                kind = "tick" if number < points else "marker"
                found.append(Event(at=(frame - 1) / brief.fps + 0.08, kind=kind))
    return sorted(found, key=lambda event: event.at)


def lift(brief: ProductionBrief, scenes: list[SceneTimes]) -> float:
    """The moment that the film works towards: in the scene that the brief names, else where the sum of two waves
    vanishes or changes most and music may be heard, else the start of the last part."""
    end = scenes[-1].start + scenes[-1].seconds
    if brief.audio and brief.audio.key_scene:
        scene = scenes[brief.audio.key_scene - 1]
        if scene.tone:  # no music there, so it comes back with more
            return min(scene.start + scene.seconds, end - 1.0)
        return scene.start + (scene.glide[1] if scene.glide else 0.0)
    best, at = 0.15, None
    for scene, times in zip(brief.scenes, scenes, strict=True):
        if isinstance(scene, ResultantWaveScene) and not times.tone:
            weight = _weight(scene.params)
            if weight >= best:
                best, at = weight, times.start + (times.glide[1] if times.glide else 0.0)
    if at is not None:
        return at
    parts = [s.start for s in scenes if not s.tone and s.start > 0]
    return parts[-1] if parts else 0.6 * end


def _weight(wave) -> float:
    """How much the height of the sum changes, as a share of the highest possible one. Silence counts half more."""
    a, b = wave.amplitude_a, wave.amplitude_b
    before, after = (
        math.sqrt(max(a * a + b * b + 2 * a * b * math.cos(math.radians(phase)), 0.0)) / (a + b)
        for phase in (wave.phase_start_deg, wave.phase_end_deg)
    )
    return abs(after - before) + (0.5 if after < 0.05 else 0.0)
