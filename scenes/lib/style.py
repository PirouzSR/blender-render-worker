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
CAP_HEIGHT_EM = 0.727  # height of a capital in Inter, as a share of the em

BACKGROUND = "#0B1220"
GRID = "#1C2A44"
AXIS = "#3A4C6E"
TEXT = "#F2F5FA"
MUTED = "#A9B6CC"
WAVE_A = "#38BDF8"
WAVE_B = "#FB923C"
SUM = "#F8FAFC"
ACCENT = "#FACC15"


def linear(hex_color: str) -> tuple[float, float, float]:
    """sRGB hex to the linear values Blender works with."""
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return r, g, b
