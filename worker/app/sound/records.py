"""What the steps of the sound leave in the job folder. A job that goes on after a restart reads these files again and
makes nothing twice, because the voice never says a sentence in exactly the same way again."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..captions import Cue

FORMAT = 1  # of these files; another number makes the worker start the sound of a job over
RATE = 48_000


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Shape(Record):
    """Everything the timing of a scene depends on, apart from the length of its sentences."""

    seconds: float = Field(description="As the brief asks for")
    lead: float = Field(description="Silence before the first word")
    first: bool
    final: bool
    tone: bool
    change: int | None = Field(
        description="Sentence with which the phase starts to change, from 0. None: nothing changes"
    )
    join: int | None = Field(description="Sentence with which wave B comes in, from 0. None: it does not wait for one")


class SentenceText(Record):
    caption: str
    words: list[tuple[str, int, bool]]  # see words.Word
    marks: list[int] = Field(description="Words with which a new caption starts; the first is 0")
    captions: list[tuple[str, ...]] = Field(description="The lines of these captions")


class SceneText(Record):
    scene: int
    shape: Shape
    sentences: list[SentenceText]


class SpeechRequest(Record):
    format: Literal[1] = FORMAT
    voice: str
    scenes: list[SceneText]


class Clip(Record):
    file: str
    sha256: str
    seconds: float
    marks: list[float] = Field(description="Seconds after the start of the clip at which the captions start")


class SpokenScene(Record):
    scene: int
    speed: float
    clips: list[Clip]


class Speech(Record):
    format: Literal[1] = FORMAT
    request_sha256: str
    voice: str
    scenes: list[SpokenScene]


class Sentence(Record):
    text: str
    spoken: str
    start: float
    end: float
    file: str


class Tone(Record):
    """Both waves of a scene as the picture shows them, see scenes/lib/law.py."""

    hz: float
    a: float
    b: float
    phase_start_deg: float
    phase_end_deg: float


class SceneTimes(Record):
    """Times inside a scene count from its first picture, all others from the start of the film."""

    scene: int
    start: float
    asked_seconds: float
    seconds: float
    speed: float | None = Field(description="Of the voice; None without a voice")
    draw: tuple[float, float] | None = Field(description="The curves are drawn, only at the start of a film")
    join: tuple[float, float] | None = Field(description="Wave B comes in")
    glide: tuple[float, float] | None = Field(description="The phase changes")
    arrivals: list[float] | None = Field(description="Of the points of a takeaway and its caveat, with a voice")
    tone: Tone | None
    sentences: list[Sentence]


class Event(Record):
    at: float
    kind: Literal["stroke", "tick", "hit", "marker", "page"]


class Timeline(Record):
    """Fixed before the first picture is drawn. Picture, captions and sound all follow it."""

    format: Literal[1] = FORMAT
    brief_sha256: str
    speech_sha256: str | None = Field(description="Of speech.json; None without a voice")
    warnings: list[str] = Field(description="What the author of the brief should know")
    fps: int
    frames: list[tuple[int, int]]
    scenes: list[SceneTimes]
    cues: list[Cue]
    events: list[Event]
    lift: float = Field(description="Where the music rises")
    opening_hum: float | None = Field(description="So long the first tone of the film is heard before the first word")
    music: str | None
    music_seed: int

    @property
    def seconds(self) -> float:
        return self.frames[-1][1] / self.fps


class Mix(Record):
    """What was put together, measured before the encoder."""

    format: Literal[1] = FORMAT
    timeline_sha256: str
    files: dict[str, str] = Field(description="Name and SHA-256")
    lufs: float
    true_peak_dbtp: float
    target_lufs: float | None = Field(description="None for a film with nothing but a few tones or strokes")
    music: dict[str, str | int | float] | None
