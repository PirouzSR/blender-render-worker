"""The HTTP and file contract. `scripts/export_schemas.py` turns these models into `schemas/*.json`.

A brief is written by a language model and must be treated as untrusted: every field is typed and
bounded, unknown fields are rejected, and nothing in it is ever used as a path, a command or code.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    field_validator,
    model_validator,
)

from .sound.words import sentences

JOB_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{2,79}$"
JobId = Annotated[str, StringConstraints(pattern=JOB_ID_PATTERN)]

MIN_DURATION_SECONDS, MAX_DURATION_SECONDS = 5, 90
MAX_SCENES = 12
# Music that the worker composes itself, see app/sound/music.py. "auto" picks one of them by the job_id.
MOODS = ("notebook", "pulse", "glass", "clockwork", "dusk", "sunrise")
MAX_SENTENCE = 300  # characters; the voice loses its melody in longer ones, and viewers the thread
Resolution = tuple[int, int]
# Exact 9:16 sizes with even sides, as H.264 with 4:2:0 colour needs them. Small ones are previews.
RESOLUTIONS: tuple[Resolution, ...] = ((1080, 1920), (720, 1280), (540, 960), (270, 480))


def _no_control_characters(value: str) -> str:
    if any(ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or c in "\u2028\u2029" for c in value):
        raise ValueError("must be a single line without control characters")
    return value


def _on_screen(max_length: int) -> Any:
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]


# As long as fits at a size that reads on a phone.
Headline = _on_screen(40)
Point = _on_screen(24)
Caveat = _on_screen(72)
Prose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# --- scenes -------------------------------------------------------------------------------------


class WaveParams(Strict):
    """Two travelling sine waves with the same wavelength and frequency; B is shifted against A."""

    headline: Headline
    amplitude_a: float = Field(default=1.0, ge=0.1, le=1.0, description="Relative to the largest drawable wave")
    amplitude_b: float = Field(default=1.0, ge=0.1, le=1.0)
    cycles_visible: float = Field(default=2.0, ge=1.0, le=4.0, description="Wavelengths across the picture")
    cycles_per_second: float = Field(default=0.4, ge=0.0, le=1.0, description="How fast the waves travel on screen")
    phase_start_deg: float = Field(default=0.0, ge=-360.0, le=360.0)
    phase_end_deg: float = Field(default=180.0, ge=-360.0, le=360.0)

    _single_line = field_validator("headline")(_no_control_characters)


class WavePairParams(WaveParams):
    headline: Headline = "Two waves, one phase shift"


class ResultantWaveParams(WaveParams):
    headline: Headline = "Now add them together"


class TakeawayParams(Strict):
    headline: Headline = "Cancellation needs"
    points: list[Point] = Field(
        default=["Same frequency", "Equal amplitude", "Opposite phase"], min_length=1, max_length=4
    )
    caveat: Caveat | None = "And only near one spot. In a room, that quiet zone is small."

    @field_validator("headline", "caveat", "points")
    @classmethod
    def _single_line(cls, value: Any) -> Any:
        for text in value if isinstance(value, list) else [value]:
            if text is not None:
                _no_control_characters(text)
        return value


class _SceneBase(Strict):
    duration_seconds: float = Field(ge=1.0, le=MAX_DURATION_SECONDS)
    narration: Prose | None = Field(default=None, description="Caption text for exactly this scene")


class _WaveScene(_SceneBase):
    """What only the scenes with two waves have besides their picture."""

    tone_hz: float | None = Field(
        default=None, ge=20, le=16_000,
        description="Real frequency of the waves, only for scenes about sound: both waves are then heard as one tone",
    )  # fmt: skip
    change_sentence: int | None = Field(
        default=None, strict=True, ge=1, le=50,
        description="Number of the sentence with which the phase starts to change, if the worker shall not choose it",
    )  # fmt: skip

    @model_validator(mode="after")
    def _change_is_said(self) -> Self:
        if self.change_sentence is not None:
            count = len(sentences(self.narration)) if self.narration else 0
            if self.change_sentence > count:
                raise ValueError(f"change_sentence is {self.change_sentence}, but there are {count} sentence(s)")
        return self


class WavePairScene(_WaveScene):
    template: Literal["wave_pair"]
    params: WavePairParams = Field(default_factory=WavePairParams)


class ResultantWaveScene(_WaveScene):
    template: Literal["resultant_wave"]
    params: ResultantWaveParams = Field(default_factory=ResultantWaveParams)


class TakeawayScene(_SceneBase):
    template: Literal["takeaway"]
    params: TakeawayParams = Field(default_factory=TakeawayParams)


Scene = Annotated[WavePairScene | ResultantWaveScene | TakeawayScene, Field(discriminator="template")]


# --- sound --------------------------------------------------------------------------------------


class Pronunciation(Strict):
    """Another spelling for the ear, for example "Fourier" as "foor-ee-ay"."""

    word: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9À-ÖØ-öø-ÿ][A-Za-z0-9À-ÖØ-öø-ÿ'-]{0,39}$")]
    say: Annotated[str, StringConstraints(pattern=r"^[A-Za-z]+(?:[ '-][A-Za-z]+)*$", max_length=60)]


class Audio(Strict):
    """The sound of the film. A brief without it makes a silent film."""

    voice: Literal["narrator", "none"] = Field(default="narrator", description="Speaks the narration of the scenes")
    music: Literal["auto", "none", *MOODS] = Field(  # type: ignore[valid-type]
        default="auto", description="Composed for this film by the worker; auto picks the mood by the job_id"
    )
    effects: bool = Field(
        default=True, strict=True, description="Quiet pencil and paper sounds for what happens in the picture"
    )
    pronunciations: list[Pronunciation] = Field(default_factory=list, max_length=20)
    tighten: bool = Field(
        default=True, strict=True,
        description="End a narrated scene soon after its last word instead of filling the time that was asked for",
    )  # fmt: skip
    key_scene: int | None = Field(
        default=None, strict=True, ge=1, le=MAX_SCENES,
        description="Number of the scene with the key moment, where the music rises; null lets the worker choose",
    )  # fmt: skip

    @field_validator("pronunciations")
    @classmethod
    def _one_way_to_say_it(cls, value: list[Pronunciation]) -> list[Pronunciation]:
        words = [hint.word.lower() for hint in value]
        if twice := sorted({word for word in words if words.count(word) > 1}):
            raise ValueError(f"more than one entry for {', '.join(twice)}")
        return value

    @property
    def hints(self) -> dict[str, str]:
        return {hint.word.lower(): hint.say for hint in self.pronunciations}


# --- brief --------------------------------------------------------------------------------------


class Approval(Strict):
    state: Literal["pending", "approved", "rejected"]
    approved_by: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    approved_at: datetime | None = None


class Claim(Strict):
    claim: Prose
    sources: list[HttpUrl] = Field(min_length=1, max_length=10)


class AssetRequirement(Strict):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    license: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    source_url: HttpUrl | None = None


class ProductionBrief(Strict):
    """What a client submits. Fields that only document the video are stored with the job, not rendered."""

    job_id: JobId
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    duration_seconds: float = Field(
        ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS, description="Exactly the sum of the scenes"
    )
    aspect_ratio: Literal["9:16"] = "9:16"
    resolution: Resolution = Field(
        default=(1080, 1920), json_schema_extra={"enum": [list(size) for size in RESOLUTIONS]}
    )
    fps: Literal[24, 25, 30, 50, 60] = 30
    script: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=12_000)]
    scenes: list[Scene] = Field(min_length=1, max_length=MAX_SCENES)
    burn_captions: bool = True
    audio: Audio | None = Field(default=None, description="Without it the film is silent")
    seed: int = Field(default=0, ge=0, le=2**31 - 1)
    approval: Approval | None = None

    audience: Prose | None = None
    learning_objective: Prose | None = None
    visual_direction: Prose | None = None
    sources: list[HttpUrl] = Field(default_factory=list, max_length=30)
    claims: list[Claim] = Field(default_factory=list, max_length=30)
    assets: list[AssetRequirement] = Field(default_factory=list, max_length=30)
    acceptance_criteria: list[Prose] = Field(default_factory=list, max_length=30)

    @field_validator("resolution")
    @classmethod
    def _known_resolution(cls, value: Resolution) -> Resolution:
        if value not in RESOLUTIONS:
            allowed = ", ".join(f"{w}x{h}" for w, h in RESOLUTIONS)
            raise ValueError(f"must be one of {allowed}")
        return value

    @model_validator(mode="after")
    def _durations_add_up(self) -> Self:
        total = math.fsum(s.duration_seconds for s in self.scenes)
        if abs(total - self.duration_seconds) > 0.01:
            raise ValueError(
                f"scene durations add up to {total:g} s, but duration_seconds is {self.duration_seconds:g}"
            )
        return self

    @model_validator(mode="after")
    def _sound_fits(self) -> Self:
        waves = [(number, s) for number, s in enumerate(self.scenes, 1) if not isinstance(s, TakeawayScene)]
        for number, scene in waves:
            if scene.tone_hz is not None and not self.audio:
                raise ValueError(f"scene {number} has a tone_hz, but the brief has no audio")
            if scene.change_sentence is not None and not self.narrated:
                raise ValueError(f"scene {number} has a change_sentence, but the brief has no voice")
        if self.audio and (self.audio.key_scene or 0) > len(self.scenes):
            raise ValueError(f"audio.key_scene is {self.audio.key_scene}, but there are {len(self.scenes)} scene(s)")
        if self.audio and self.audio.voice != "none":
            if not self.narrated:
                raise ValueError("audio.voice needs a narration in at least one scene; the script is not spoken")
            for number, scene in enumerate(self.scenes, 1):
                if any(len(text) > MAX_SENTENCE for text in sentences(scene.narration or "")):
                    raise ValueError(f"scene {number} has a sentence of more than {MAX_SENTENCE} characters")
        return self

    @property
    def narrated(self) -> bool:
        """A voice speaks in this film."""
        return bool(self.audio and self.audio.voice != "none" and any(scene.narration for scene in self.scenes))

    @property
    def approved(self) -> bool:
        return self.approval is not None and self.approval.state == "approved"

    @property
    def total_frames(self) -> int:
        return self.scene_frames()[-1][1]

    def scene_frames(self) -> list[tuple[int, int]]:
        """First and last frame of every scene, counted from 1, without gaps or drift from rounding."""
        ranges, start, elapsed = [], 1, 0.0
        for scene in self.scenes:
            elapsed += scene.duration_seconds
            end = round(elapsed * self.fps)
            ranges.append((start, end))
            start = end + 1
        return ranges

    def texts(self) -> list[str]:
        """Everything a viewer will read."""
        texts = [self.script]
        for scene in self.scenes:
            texts += [scene.narration or "", scene.params.headline]
            if isinstance(scene, TakeawayScene):
                texts += [*scene.params.points, scene.params.caveat or ""]
        return texts

    def points(self) -> list[str]:
        return [point for scene in self.scenes if isinstance(scene, TakeawayScene) for point in scene.params.points]

    @property
    def motionless(self) -> bool:
        """The author asked for a still picture."""
        return all(
            isinstance(scene.params, WaveParams)
            and scene.params.cycles_per_second == 0
            and scene.params.phase_start_deg == scene.params.phase_end_deg
            for scene in self.scenes
        )

    def fingerprint(self) -> str:
        """Same film, same value, whatever the spacing of the JSON or the time stamp of the approval."""
        content = self.model_dump(mode="json", exclude={"approval"})
        # Fields that came after 0.2.0 count only when they are used, so that older briefs keep their value.
        if content["audio"] is None:
            del content["audio"]
        for scene in content["scenes"]:
            for name in ("tone_hz", "change_sentence"):
                if scene.get(name, 0) is None:
                    del scene[name]
        canonical = json.dumps(content, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


# --- job state ----------------------------------------------------------------------------------


class JobStatus(StrEnum):
    QUEUED = "queued"
    VALIDATING = "validating"
    RENDERING = "rendering"
    ENCODING = "encoding"
    QC = "qc"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED)


class Progress(Strict):
    frames_done: int = 0
    frames_total: int = 0
    percent: float = Field(default=0.0, ge=0, le=100, description="Share of frames rendered, not of time")


class ErrorInfo(Strict):
    code: str
    message: str
    log: str = Field(description="Path of the job log, relative to the workspace")


class RenderInfo(Strict):
    engine: str
    device: Literal["gpu", "cpu"]
    renderer: str
    blender_version: str
    frames_dir: str
    seconds: float
    seconds_per_frame: float | None = Field(description="Null when every frame came from an earlier run")


class SceneSound(Strict):
    """What the voice made of a scene."""

    scene: int = Field(description="Counted from 1")
    asked_seconds: float = Field(description="As in the brief")
    seconds: float = Field(description="In the film: what the narration needs, if it has one")
    speech_start: float | None = Field(
        description="First word, in seconds from the start of the film; null without a voice"
    )
    speech_end: float | None
    speed: float | None = Field(description="Of the voice, 1 to 1.06")
    spoken: str | None = Field(description="The narration as it was read, with numbers, units and signs in words")


class AudioInfo(Strict):
    voice: Literal["narrator", "none"]
    voice_model: str | None = Field(description="Program, model and speaker")
    music: str | None = Field(description="Mood, also when the brief said auto; null without music")
    music_seed: int | None = Field(description="Together with the mood and the times it gives the same piece again")
    music_key: str | None
    music_bpm: float | None
    effects: bool
    tones_hz: list[float]
    duration_seconds: float = Field(description="Of the film, which can be shorter or longer than the brief")
    lufs: float | None = Field(description="Loudness of the finished film; null until it is measured")
    true_peak_dbtp: float | None
    scenes: list[SceneSound]


class Artifact(Strict):
    kind: Literal["video", "thumbnail", "captions", "timeline", "qc_report", "layout_report", "blend", "brief", "log"]
    path: str = Field(description="Relative to the workspace")
    size_bytes: int
    sha256: str
    media_type: str


class JobManifest(Strict):
    """`manifest.json` in the job folder and the answer of `GET /v1/jobs/{job_id}`."""

    schema_version: Literal[1] = 1
    job_id: JobId
    status: JobStatus
    brief_sha256: str
    worker_version: str
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    progress: Progress = Field(default_factory=Progress)
    interruptions: int = Field(default=0, description="How often the worker died in the middle of this job")
    warnings: list[str] = Field(default_factory=list)
    error: ErrorInfo | None = None
    render: RenderInfo | None = None
    audio: AudioInfo | None = Field(
        default=None, description="Null for a silent film, else set once the times are fixed"
    )
    qc_passed: bool | None = None
    artifacts: list[Artifact] = Field(default_factory=list)


class JobSubmission(Strict):
    """Answer of `POST /v1/jobs`."""

    job_id: JobId
    status: JobStatus
    duplicate: bool = Field(description="True when this exact brief was already known; nothing was started")
    status_url: str


class ArtifactManifest(Strict):
    """Answer of `GET /v1/jobs/{job_id}/artifacts`: metadata only, the files stay in the workspace."""

    job_id: JobId
    status: JobStatus
    artifacts: list[Artifact]


class QcCheck(Strict):
    name: str
    passed: bool
    expected: str
    actual: str


class QcReport(Strict):
    """`qc.json` in the job folder."""

    schema_version: Literal[1] = 1
    job_id: JobId
    passed: bool
    checked_at: datetime
    checks: list[QcCheck]
    warnings: list[str] = Field(default_factory=list, description="About the sound; they also come to the job")
    lufs: float | None = Field(default=None, description="Null for a silent film")
    true_peak_dbtp: float | None = None


class GpuHealth(Strict):
    state: Literal["pending", "available", "unavailable", "disabled"]
    renderer: str | None = None
    detail: str | None = None


class VoiceHealth(Strict):
    state: Literal["pending", "available", "unavailable"]
    model: str | None = None
    detail: str | None = None


class Health(Strict):
    """Answer of `GET /health`. `error` comes with HTTP 503."""

    status: Literal["ok", "degraded", "error"]
    problems: list[str]
    worker_version: str
    blender_version: str | None
    ffmpeg_version: str | None
    workspace_writable: bool
    free_disk_gb: float | None
    gpu: GpuHealth
    voice: VoiceHealth = Field(description="Without it, briefs with a narrator fail and all others still render")
    queued_jobs: int
    active_jobs: list[str]
