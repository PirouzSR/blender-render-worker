"""Worker configuration. Everything comes from environment variables, read once at start-up."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

MIN_TOKEN_LENGTH = 32
# A Compose file pasted without filling in the secret must not start a worker with a guessable token.
_PLACEHOLDER_MARKERS = ("${", "replace", "change-me", "changeme", "placeholder", "<", "example")


class ConfigError(ValueError):
    """The environment does not describe a worker that is safe to start."""


@dataclass(frozen=True)  # no slots: from_env reads the defaults from the class
class Settings:
    api_token: str
    workspace_root: Path = Path("/workspace")
    scenes_dir: Path = Path("/opt/render-worker/scenes")
    fonts_dir: Path = Path("/opt/render-worker/fonts")
    blender_bin: str = "blender"
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    voice_dir: Path = Path("/opt/render-worker/voice")
    narrator: tuple[str, ...] = ()  # another program that speaks, only for tests
    host: str = "0.0.0.0"  # noqa: S104 - inside the container; the Compose file decides what is published
    port: int = 8000
    max_concurrent_renders: int = 1
    render_device: str = "auto"
    egl_vendor_file: Path = Path("/opt/render-worker/egl/10_nvidia.json")
    require_approval: bool = True
    max_queued_jobs: int = 20
    max_body_bytes: int = 256 * 1024
    render_timeout_s: float = 12 * 3600
    stall_timeout_s: float = 600
    encode_timeout_s: float = 1800
    speech_timeout_s: float = 1200
    min_free_disk_gb: float = 5.0
    max_interruptions: int = 3
    log_level: str = "INFO"

    @property
    def jobs_dir(self) -> Path:
        return self.workspace_root / "jobs"

    @property
    def cache_dir(self) -> Path:
        """Home folder of Blender: compiled shaders survive a restart of the container here."""
        return self.workspace_root / ".cache"

    @property
    def diagnostics_dir(self) -> Path:
        return self.workspace_root / "diagnostics"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        reader = _Reader(env)
        return cls(
            api_token=_token(env.get("WORKER_API_TOKEN", "")),
            workspace_root=Path(env.get("WORKSPACE_ROOT") or "/workspace").resolve(),
            scenes_dir=Path(env.get("SCENES_DIR") or cls.scenes_dir).resolve(),
            fonts_dir=Path(env.get("FONTS_DIR") or cls.fonts_dir).resolve(),
            blender_bin=env.get("BLENDER_BIN") or cls.blender_bin,
            ffmpeg_bin=env.get("FFMPEG_BIN") or cls.ffmpeg_bin,
            ffprobe_bin=env.get("FFPROBE_BIN") or cls.ffprobe_bin,
            voice_dir=Path(env.get("VOICE_DIR") or cls.voice_dir).resolve(),
            host=env.get("HOST") or cls.host,
            port=reader.integer("PORT", cls.port, 1, 65535),
            max_concurrent_renders=reader.integer("MAX_CONCURRENT_RENDERS", 1, 1, 4),
            render_device=reader.choice("RENDER_DEVICE", cls.render_device, ("auto", "gpu", "cpu")),
            require_approval=reader.boolean("REQUIRE_APPROVAL", cls.require_approval),
            max_queued_jobs=reader.integer("MAX_QUEUED_JOBS", cls.max_queued_jobs, 1, 500),
            max_body_bytes=reader.integer("MAX_BODY_BYTES", cls.max_body_bytes, 1024, 4 * 1024 * 1024),
            render_timeout_s=reader.number("RENDER_TIMEOUT_SECONDS", cls.render_timeout_s, 1, 7 * 86400),
            stall_timeout_s=reader.number("STALL_TIMEOUT_SECONDS", cls.stall_timeout_s, 1, 86400),
            encode_timeout_s=reader.number("ENCODE_TIMEOUT_SECONDS", cls.encode_timeout_s, 1, 86400),
            speech_timeout_s=reader.number("SPEECH_TIMEOUT_SECONDS", cls.speech_timeout_s, 1, 86400),
            min_free_disk_gb=reader.number("MIN_FREE_DISK_GB", cls.min_free_disk_gb, 0, 100_000),
            max_interruptions=reader.integer("MAX_INTERRUPTIONS", cls.max_interruptions, 0, 100),
            log_level=reader.choice("LOG_LEVEL", cls.log_level, ("DEBUG", "INFO", "WARNING", "ERROR")),
        )


@dataclass(frozen=True, slots=True)
class _Reader:
    env: Mapping[str, str]

    def number(self, name: str, default: float, low: float, high: float) -> float:
        raw = self.env.get(name, "").strip()
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            raise ConfigError(f"{name} must be a number, got {raw!r}") from None
        if not low <= value <= high:
            raise ConfigError(f"{name} must be between {low} and {high}, got {raw}")
        return value

    def integer(self, name: str, default: int, low: int, high: int) -> int:
        value = self.number(name, default, low, high)
        if value != int(value):
            raise ConfigError(f"{name} must be a whole number, got {value}")
        return int(value)

    def boolean(self, name: str, default: bool) -> bool:
        raw = self.env.get(name, "").strip().lower()
        if not raw:
            return default
        if raw in ("1", "true", "yes", "on"):
            return True
        if raw in ("0", "false", "no", "off"):
            return False
        raise ConfigError(f"{name} must be true or false, got {raw!r}")

    def choice(self, name: str, default: str, allowed: tuple[str, ...]) -> str:
        raw = self.env.get(name, "").strip()
        if not raw:
            return default
        for option in allowed:
            if raw.lower() == option.lower():
                return option
        raise ConfigError(f"{name} must be one of {', '.join(allowed)}, got {raw!r}")


def _token(raw: str) -> str:
    """Refuse to start without a real secret. The value itself is never put in a message."""
    token = raw.strip()
    if not token:
        raise ConfigError("WORKER_API_TOKEN is not set. Generate one with: openssl rand -hex 32")
    if any(marker in token.lower() for marker in _PLACEHOLDER_MARKERS):
        raise ConfigError("WORKER_API_TOKEN still holds a placeholder. Generate one with: openssl rand -hex 32")
    if len(token) < MIN_TOKEN_LENGTH:
        raise ConfigError(f"WORKER_API_TOKEN must be at least {MIN_TOKEN_LENGTH} characters long")
    if not token.isascii() or any(c.isspace() for c in token):
        raise ConfigError("WORKER_API_TOKEN must be plain ASCII without spaces")
    return token
