"""Letter widths and coverage of the font on screen. Blender draws a missing letter as an empty box, silently."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from pathlib import Path

from fontTools.ttLib import TTFont

REGULAR, BOLD = "SofiaSans-SemiBold.ttf", "SofiaSans-ExtraBold.ttf"


class Font:
    def __init__(self, path: Path) -> None:
        font = TTFont(path, lazy=True)
        self._units = font["head"].unitsPerEm
        advances, characters = font["hmtx"].metrics, font.getBestCmap()
        # The font also maps control characters. A NUL would silently end all captions behind it.
        visible = {chr(code): glyph for code, glyph in characters.items() if unicodedata.category(chr(code))[0] != "C"}
        self._width = {character: advances[glyph][0] for character, glyph in visible.items()}

    def width(self, text: str, em: float) -> float:
        """Without kerning, which changes a line by a few pixels at most."""
        return sum(self._width.get(c, self._units) for c in text) * em / self._units

    def missing(self, texts: Iterable[str]) -> list[str]:
        return sorted({c for text in texts for c in text if not c.isspace() and c not in self._width})
