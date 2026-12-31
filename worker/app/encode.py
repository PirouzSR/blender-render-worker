"""PNG frames, captions and the sound, or silence, become one MP4. All arguments are built here."""

from __future__ import annotations

from pathlib import Path

from .captions import CAPTION_EM_PX, Cue
from .config import Settings
from .errors import JobError
from .models import ProductionBrief
from .procs import JobLog, StopSignal, run
from .render import raise_if_stopped

AUDIO_RATE = 48_000
AAC_DELAY = 1024  # samples that the encoder puts first
# On the 1080 x 1920 canvas of scenes/lib/style.py; libass scales it to the real size.
_CAPTION_LEFT_PX, _CAPTION_BOTTOM_PX = 120, 1248
# libass counts a font size from the highest to the lowest letter, which is 1.31 em in Sofia Sans ExtraBold.
_CAPTION_SIZE = round(CAPTION_EM_PX * 1.31)
_ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, \
Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, \
MarginV, Encoding
Style: Caption,Sofia Sans ExtraBold,{size},&H002B2113,&H002B2113,&H00E1F1EA,&H00E1F1EA,0,0,0,0,100,100,0,0,1,5,0,1,{left},0,{bottom},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def to_ass(cues: list[Cue]) -> str:
    def stamp(seconds: float) -> str:
        cs = round(seconds * 100)
        return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"

    return _ASS_HEADER.format(size=_CAPTION_SIZE, left=_CAPTION_LEFT_PX, bottom=1920 - _CAPTION_BOTTOM_PX) + "".join(
        f"Dialogue: 0,{stamp(c.start)},{stamp(c.end)},Caption,,0,0,0,,{'\\N'.join(map(_plain, c.lines))}\n"
        for c in cues
    )


def _plain(text: str) -> str:
    """Caption text is only ever text: braces open style commands in .ass, a backslash starts one."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


def ffmpeg_argv(
    settings: Settings, brief: ProductionBrief, frames_dir: Path, output: Path, *, captions: bool,
    sound: Path | None = None,
) -> list[str]:  # fmt: skip
    frames, fps = brief.total_frames, brief.fps
    filters = [f"ass=filename=captions.ass:fontsdir={settings.fonts_dir}"] if captions else []
    filters += [
        "scale=in_range=pc:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int",
        "format=yuv420p",
        "setsar=1",
        # The options -color_* alone lose against the sRGB tags of the PNG files.
        "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
    ]
    # YouTube and Instagram both ask for files without edit lists. Without one, players do not skip what the AAC encoder
    # puts first, so real sound starts these 21 ms early.
    early = ["-af", f"atrim=start_sample={AAC_DELAY},asetpts=PTS-STARTPTS,apad"] if sound else []
    silence = ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_RATE}"]
    return [
        settings.ffmpeg_bin, "-nostdin", "-hide_banner", "-y", "-loglevel", "warning",
        "-framerate", str(fps), "-start_number", "1", "-i", str(frames_dir / "frame_%05d.png"),
        *(["-i", str(sound)] if sound else silence),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", ",".join(filters), *early,
        "-fps_mode", "cfr", "-r", str(fps), "-t", f"{frames / fps:.6f}",
        # YouTube asks for closed groups of half a second and two B-frames; four references keep level 4.
        "-c:v", "libx264", "-preset", "slow", "-refs", "4", "-crf", "17", "-profile:v", "high",
        "-maxrate", "20M", "-bufsize", "40M",  # Instagram takes at most 25 Mbit/s
        "-g", str(fps // 2), "-bf", "2", "-flags", "+cgop",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart+negative_cts_offsets", "-use_editlist", "0", "-map_metadata", "-1",
        str(output),
    ]  # fmt: skip


def encode(
    settings: Settings, brief: ProductionBrief, job_dir: Path, frames_dir: Path, cues: list[Cue], log: JobLog,
    stop: StopSignal, sound: Path | None = None,
) -> Path:  # fmt: skip
    burn = brief.burn_captions and bool(cues)
    if burn:
        (job_dir / "captions.ass").write_text(to_ass(cues), encoding="utf-8")
    final = job_dir / "exports" / "final.mp4"
    partial = final.with_name("partial.mp4")
    finished = run(
        ffmpeg_argv(settings, brief, frames_dir, partial, captions=burn, sound=sound),
        log=log, source="ffmpeg", timeout_s=settings.encode_timeout_s, stop=stop, cwd=job_dir,
    )  # fmt: skip
    raise_if_stopped(finished)
    if not finished.ok:
        cause = finished.tail[-1] if finished.tail else "no output"
        raise JobError("encode_failed", f"FFmpeg ended with {finished.describe()}: {cause}")
    partial.replace(final)
    return final
