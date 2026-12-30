"""Look and layout. Change colours, font and spacing of every film here.

Layout numbers are pixels on a 1080 x 1920 canvas, origin top left, whatever size is rendered.
"""

from __future__ import annotations

CANVAS_W, CANVAS_H = 1080, 1920
PX = 0.01  # Blender units per pixel

# What the vertical ad templates of YouTube, TikTok and Instagram all leave free (checked 2026-12-29).
# None of them publishes a figure for normal posts, so this is on the cautious side. Curves may run
# out of the box, text may not.
SAFE_LEFT, SAFE_TOP, SAFE_BOTTOM = 120, 288, 1248
SAFE_RIGHT_UPPER, SAFE_RIGHT_LOWER, BUTTONS_FROM = 888, 780, 840  # TikTok's buttons start at y = 840
# The burned-in captions fill the lowest part of the box (worker/app/encode.py); scenes leave it free.
CAPTION_TOP = 1100

MIN_TEXT_PX = 44  # smallest letter size (em) that still reads on a phone
LINE_HEIGHT_EM = 1.2
FONT_REGULAR, FONT_BOLD = "SofiaSans-SemiBold.ttf", "SofiaSans-ExtraBold.ttf"
CAP_HEIGHT_EM = 0.655  # height of a capital in Sofia Sans ExtraBold, as a share of the em
LINE_PX, RESULT_PX, AXIS_PX = 9, 16, 3  # a wave, the sum that is always the thickest line, an axis
HEADLINE_PX = 72

# Hatching at 45 degrees fills the area between a wave and its axis. The slant tells A from B without any colour.
HATCH_PITCH_PX, HATCH_PX, HATCH_ALPHA = 21, 3, 0.75
RISING, FALLING = 1, -1  # seen from left to right: A rises, B falls
LABEL_MARGIN_PX = 8  # the hatching keeps this distance from a text

BACKGROUND = "#EAF1E1"
GRID = "#CBDBC4"
AXIS = "#6B7D6E"
TEXT = "#13212B"
MUTED = "#4A5B58"
WAVE_A = "#0B5FA5"
WAVE_B = "#B34500"
SUM = "#13212B"
FIELD = "#6D3C9E"
FORCE = "#B3122E"
POTENTIAL_HIGH = "#B4532A"
POTENTIAL_LOW = "#2F5FA8"
MATERIAL = "#5E6B66"
ACCENT = "#FFE14D"
# A point on a curve: discs (radius, colour) from back to front. Only the result gets the highlighter.
POINT = ((17, BACKGROUND), (10, TEXT))
RESULT_POINT = ((24, ACCENT), (10, TEXT))


def linear(hex_color: str) -> tuple[float, float, float]:
    """sRGB hex to the linear values Blender works with."""
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return r, g, b
