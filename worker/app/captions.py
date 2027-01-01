"""Turns narration into timed captions: an .ass file to burn in and an .srt file to upload."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .fonts import Font, plain
from .models import ProductionBrief

CAPTION_EM_PX = 56
MAX_LINE_PX = 660  # from the left edge of the safe area to the buttons that TikTok draws on the right
MAX_LINES = 2

GLUE = "\u00a0"  # str.split() would cut here, too, so words are split at " "
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True, slots=True)
class Cue:
    start: float
    end: float
    lines: tuple[str, ...]


def build_cues(brief: ProductionBrief, font: Font) -> list[Cue]:
    """Scenes with narration get their own text at their own time; otherwise the script runs through."""
    frames = brief.scene_frames()
    if any(scene.narration for scene in brief.scenes):
        spans = [
            ((first - 1) / brief.fps, last / brief.fps, scene.narration)
            for (first, last), scene in zip(frames, brief.scenes, strict=True)
            if scene.narration
        ]
    else:
        spans = [(0.0, brief.total_frames / brief.fps, brief.script)]
    return [cue for start, end, text in spans for cue in _cues_for(text, start, end, font)]


def _cues_for(text: str, start: float, end: float, font: Font) -> list[Cue]:
    blocks = _blocks(text, font)
    # Too much text for the time: longer blocks are not possible, so fewer characters per second is
    # the author's problem to fix. Cues still never overlap or leave the scene.
    weights = [max(len(" ".join(block)), 12) for block in blocks]
    total, cursor, cues = sum(weights), start, []
    for block, weight in zip(blocks, weights, strict=True):
        length = (end - start) * weight / total
        cues.append(Cue(cursor, min(cursor + length, end), block))
        cursor += length
    return cues


def _blocks(text: str, font: Font) -> list[tuple[str, ...]]:
    """Blocks of at most two short lines that do not run across the end of a sentence."""
    return [block for sentence in _SENTENCE_END.split(plain(text)) for block in sentence_blocks(sentence, font)]


# A number belongs to what stands behind it, a unit or a sign, and a sign to the number behind it.
_BEHIND_NUMBER = re.compile(
    r"(?<=[\d½⅓⅔¼¾]) (?=[%°×·÷=≈±+−/]|(?:[^\W\d_]{1,4}|degrees?|percent)(?:[²³]|/[^\W\d_]{1,3}[²³]?)?(?![^\W\d_]))"
)
_BEFORE_NUMBER = re.compile(r"(?<=[×·÷=≈±+−~<>≤≥]) (?=[\d½⅓⅔¼¾.])")


def sentence_blocks(sentence: str, font: Font, *, glue: bool = False) -> list[tuple[str, ...]]:
    """With `glue` a number stays together with its unit, if the line is long enough for both. Silent films keep the
    captions that they always had."""
    text = plain(sentence)
    if glue:
        text = _BEFORE_NUMBER.sub(GLUE, _BEHIND_NUMBER.sub(GLUE, text))
    lines = _wrap(text, font)
    if glue and len(lines) > MAX_LINES:
        lines = _even(text, font, lines)
    blocks = [_balance(lines[i : i + MAX_LINES], font) for i in range(0, len(lines), MAX_LINES)]
    return [tuple(line.replace(GLUE, " ") for line in block) for block in blocks]


def _even(text: str, font: Font, lines: list[str]) -> list[str]:
    """The narrowest lines that need no more captions, so that no caption is left with one word of the sentence."""
    most = MAX_LINES * math.ceil(len(lines) / MAX_LINES)
    widest = max(font.width(word, CAPTION_EM_PX) for word in text.split(" "))  # stays whole if it can
    low, high = min(max(0.5 * MAX_LINE_PX, widest), MAX_LINE_PX), float(MAX_LINE_PX)
    for _ in range(8):
        middle = (low + high) / 2
        tried = _wrap(text, font, middle)
        if len(tried) <= most:
            lines, high = tried, middle
        else:
            low = middle
    return lines


def _balance(lines: list[str], font: Font) -> tuple[str, ...]:
    """Two lines of about the same length instead of a full one and a single word."""
    if len(lines) < 2:
        return tuple(lines)
    words = " ".join(lines).split(" ")
    breaks = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    return min(breaks, key=lambda pair: max(font.width(line, CAPTION_EM_PX) for line in pair))


def _wrap(sentence: str, font: Font, width: float = MAX_LINE_PX) -> list[str]:
    def fits(text: str) -> bool:
        return font.width(text, CAPTION_EM_PX) <= width

    lines: list[str] = []
    words = [part for word in sentence.split(" ") for part in ([word] if fits(word) else word.split(GLUE))]
    for word in words:
        if lines and fits(f"{lines[-1]} {word}"):
            lines[-1] += f" {word}"
            continue
        while not fits(word):  # a single endless word must not leave the picture
            cut = next(n for n in range(1, len(word)) if not fits(word[: n + 1]))
            lines.append(word[:cut])
            word = word[cut:]
        lines.append(word)
    return lines


def slowest_reading_speed(cues: list[Cue]) -> float:
    """Highest characters per second any cue asks of the viewer."""
    return max((len(" ".join(c.lines)) / max(c.end - c.start, 0.01) for c in cues), default=0.0)


def to_srt(cues: list[Cue]) -> str:
    def stamp(seconds: float) -> str:
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    return "\n".join(
        f"{i}\n{stamp(c.start)} --> {stamp(c.end)}\n" + "\n".join(c.lines) + "\n" for i, c in enumerate(cues, 1)
    )
