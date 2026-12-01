"""Bounded offline stereo spatial-audio processing.

This is a lightweight binaural-cue effect, not a measured HRTF renderer.
It adds time-varying interaural level/time cues and short cross-channel echoes.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SpatialAudioError(ValueError):
    """Raised when an audio file or processing configuration is invalid."""


@dataclass(frozen=True, slots=True)
class SpatialAudioConfig:
    rotation_seconds: float = 8.0
    wet: float = 0.12
    max_duration_seconds: float = 180.0
    max_input_bytes: int = 100 * 1024 * 1024

    def validate(self) -> None:
        numeric_values = (
            self.rotation_seconds,
            self.wet,
            self.max_duration_seconds,
        )
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in numeric_values
        ):
            raise SpatialAudioError("audio configuration values must be finite numbers")
        if not 0.5 <= self.rotation_seconds <= 120:
            raise SpatialAudioError("rotation_seconds must be between 0.5 and 120")
        if not 0 <= self.wet <= 0.35:
            raise SpatialAudioError("wet must be between 0 and 0.35")
        if not 1 <= self.max_duration_seconds <= 180:
            raise SpatialAudioError("max_duration_seconds must be between 1 and 180")
        if (
            isinstance(self.max_input_bytes, bool)
            or not isinstance(self.max_input_bytes, int)
            or self.max_input_bytes < 1
        ):
            raise SpatialAudioError("max_input_bytes must be a positive integer")


def _fractional_delay(signal: Any, delay_samples: Any, numpy: Any) -> Any:
    """Apply a bounded, vectorized fractional delay with zero-filled history."""
    indexes = numpy.arange(signal.shape[0], dtype=numpy.float64) - delay_samples
    lower = numpy.floor(indexes).astype(numpy.int64)
    fraction = indexes - lower
    lower_valid = lower >= 0
    upper_valid = lower + 1 < signal.shape[0]
    lower_values = numpy.zeros(signal.shape[0], dtype=numpy.float32)
    upper_values = numpy.zeros(signal.shape[0], dtype=numpy.float32)
    lower_values[lower_valid] = signal[lower[lower_valid]]
    upper_values[upper_valid] = signal[(lower + 1)[upper_valid]]
    return lower_values * (1.0 - fraction) + upper_values * fraction


def render_spatial_audio(samples: Any, sample_rate: int, config: SpatialAudioConfig | None = None) -> Any:
    """Render mono/stereo float samples into a moving stereo binaural-cue effect."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on optional installation
        raise SpatialAudioError("Install the audio extra: pip install 'mr-siavash-el-ai[audio]'") from exc

    settings = config or SpatialAudioConfig()
    settings.validate()
    audio = np.asarray(samples, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[:, np.newaxis]
    if audio.ndim != 2 or audio.shape[1] not in (1, 2):
        raise SpatialAudioError("audio must contain one or two channels")
    if audio.shape[0] == 0:
        raise SpatialAudioError("audio is empty")
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or not 8000 <= sample_rate <= 48000:
        raise SpatialAudioError("sample_rate must be an integer between 8000 and 48000")
    if audio.shape[0] / sample_rate > settings.max_duration_seconds:
        raise SpatialAudioError("audio exceeds the configured duration limit")
    if not np.isfinite(audio).all():
        raise SpatialAudioError("audio contains NaN or infinite samples")

    # Rotate the stereo mid signal as one source while retaining a restrained
    # side signal. This avoids collapsing ordinary stereo music to mono and keeps
    # anti-phase side information from disappearing during the downmix.
    if audio.shape[1] == 1:
        mono = audio[:, 0]
        side = np.zeros_like(mono)
    else:
        mono = (audio[:, 0] + audio[:, 1]) * 0.5
        side = (audio[:, 0] - audio[:, 1]) * 0.5
    mono = np.clip(mono, -1.0, 1.0)
    side = np.clip(side, -1.0, 1.0)
    time_axis = np.arange(mono.shape[0], dtype=np.float64) / sample_rate
    azimuth = 2.0 * np.pi * time_axis / settings.rotation_seconds
    pan = np.sin(azimuth)
    magnitude = np.abs(pan)

    left_gain = np.sqrt((1.0 - pan) * 0.5)
    right_gain = np.sqrt((1.0 + pan) * 0.5)
    max_itd_samples = 0.00065 * sample_rate
    left = mono * left_gain + side * 0.5
    right = mono * right_gain - side * 0.5

    # A positive pan places the source on the right, making the left ear farther.
    left = _fractional_delay(left, np.maximum(pan, 0.0) * max_itd_samples, np)
    right = _fractional_delay(right, np.maximum(-pan, 0.0) * max_itd_samples, np)
    far_attenuation = 1.0 - 0.30 * magnitude
    left *= np.where(pan > 0, far_attenuation, 1.0)
    right *= np.where(pan < 0, far_attenuation, 1.0)

    # Two short, bounded cross-channel reflections provide a restrained room cue.
    wet = settings.wet
    if wet:
        delay_a = max(1, int(sample_rate * 0.037))
        delay_b = max(1, int(sample_rate * 0.061))
        reflected_left = np.zeros_like(left)
        reflected_right = np.zeros_like(right)
        reflected_left[delay_a:] += right[:-delay_a] * (wet * 0.55)
        reflected_right[delay_a:] += left[:-delay_a] * (wet * 0.55)
        reflected_left[delay_b:] += left[:-delay_b] * (wet * 0.25)
        reflected_right[delay_b:] += right[:-delay_b] * (wet * 0.25)
        left = left + reflected_left
        right = right + reflected_right

    stereo = np.column_stack((left, right)).astype(np.float32, copy=False)
    peak = float(np.max(np.abs(stereo)))
    if peak > 0.98:
        stereo *= 0.98 / peak
    return np.clip(stereo, -1.0, 1.0)


def process_spatial_audio_bytes(
    payload: bytes,
    config: SpatialAudioConfig | None = None,
    *,
    max_input_bytes: int = 20_000_000,
    max_output_bytes: int = 20_000_000,
    max_duration_seconds: float = 90.0,
) -> bytes:
    """Process one bounded audio payload into stereo PCM-16 WAV bytes."""
    import io

    try:
        import soundfile as sf
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError(
            "Install the audio extra: pip install 'mr-siavash-el-ai[audio]'"
        ) from exc
    if not isinstance(payload, bytes) or not payload:
        raise SpatialAudioError("audio payload is empty or invalid")
    if (
        isinstance(max_input_bytes, bool) or not isinstance(max_input_bytes, int)
        or max_input_bytes < 1
        or isinstance(max_output_bytes, bool) or not isinstance(max_output_bytes, int)
        or max_output_bytes < 1
    ):
        raise SpatialAudioError("audio byte limits are invalid")
    if len(payload) > max_input_bytes:
        raise SpatialAudioError("audio payload exceeds the configured input limit")
    if (
        isinstance(max_duration_seconds, bool)
        or not isinstance(max_duration_seconds, (int, float))
        or not math.isfinite(max_duration_seconds)
        or not 1 <= max_duration_seconds <= 90
    ):
        raise SpatialAudioError("audio duration limit must be between 1 and 90 seconds")

    is_wav = len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WAVE"
    is_flac = payload.startswith(b"fLaC")
    is_ogg = payload.startswith(b"OggS")
    is_mp3 = payload.startswith(b"ID3") or (
        len(payload) >= 2 and payload[0] == 0xFF and (payload[1] & 0xE0) == 0xE0
    )
    if not (is_wav or is_flac or is_ogg or is_mp3):
        raise SpatialAudioError("supported audio signatures are WAV, FLAC, OGG and MP3")

    settings = config or SpatialAudioConfig(max_duration_seconds=max_duration_seconds)
    settings.validate()
    source = io.BytesIO(payload)
    try:
        info = sf.info(source)
        if info.channels not in (1, 2):
            raise SpatialAudioError("only mono and stereo audio are supported")
        if not 8000 <= info.samplerate <= 48000:
            raise SpatialAudioError("audio sample rate must be between 8000 and 48000 Hz")
        if info.duration <= 0 or info.duration > max_duration_seconds:
            raise SpatialAudioError("audio duration exceeds the 90-second processing limit")
        if isinstance(info.frames, bool) or not isinstance(info.frames, int) or info.frames < 1:
            raise SpatialAudioError("audio frame count is invalid")
        # PCM-16 stereo WAV requires four bytes per frame plus its fixed header.
        # Reject oversized output from metadata before allocating decoded samples.
        if info.frames * 4 + 44 > max_output_bytes:
            raise SpatialAudioError("rendered WAV would exceed the configured output limit")
        source.seek(0)
        samples, sample_rate = sf.read(source, dtype="float32", always_2d=True)
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("audio format is not supported by the installed decoder") from exc

    rendered = render_spatial_audio(samples, int(sample_rate), settings)
    output = io.BytesIO()
    try:
        sf.write(output, rendered, int(sample_rate), format="WAV", subtype="PCM_16")
    except Exception as exc:
        raise SpatialAudioError("spatial audio WAV encoding failed") from exc
    result = output.getvalue()
    if not result or len(result) > max_output_bytes:
        raise SpatialAudioError("rendered WAV exceeds the configured output limit")
    return result


def process_audio_file(
    input_path: str | Path,
    output_path: str | Path,
    config: SpatialAudioConfig | None = None,
) -> dict[str, object]:
    """Read a supported audio file and write a PCM-16 stereo WAV result."""
    try:
        import soundfile as sf
    except ImportError as exc:  # pragma: no cover - depends on optional installation
        raise SpatialAudioError("Install the audio extra: pip install 'mr-siavash-el-ai[audio]'") from exc

    settings = config or SpatialAudioConfig()
    settings.validate()
    source = Path(input_path)
    destination = Path(output_path)
    if not source.is_file():
        raise SpatialAudioError("input file does not exist")
    if source.stat().st_size > settings.max_input_bytes:
        raise SpatialAudioError("input file exceeds the configured size limit")
    if source.resolve() == destination.resolve():
        raise SpatialAudioError("input and output paths must be different")

    try:
        info = sf.info(str(source))
    except Exception as exc:
        raise SpatialAudioError("input format is not supported by the installed audio decoder") from exc
    if info.channels not in (1, 2):
        raise SpatialAudioError("only mono and stereo input files are supported")
    if info.samplerate < 8000 or info.samplerate > 48000:
        raise SpatialAudioError("sample rate must be between 8000 and 48000 Hz")
    if info.duration > settings.max_duration_seconds:
        raise SpatialAudioError("audio exceeds the configured duration limit")

    try:
        samples, sample_rate = sf.read(str(source), dtype="float32", always_2d=True)
        rendered = render_spatial_audio(samples, int(sample_rate), settings)
        destination.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(destination), rendered, int(sample_rate), format="WAV", subtype="PCM_16")
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("audio processing or WAV output failed") from exc

    return {
        "input": source.name,
        "output": destination.name,
        "sample_rate": int(sample_rate),
        "duration_seconds": round(rendered.shape[0] / sample_rate, 3),
        "channels": 2,
        "format": "WAV/PCM_16",
        "rotation_seconds": settings.rotation_seconds,
        "wet": settings.wet,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a moving stereo spatial-audio WAV file.")
    parser.add_argument("input", help="Input audio file supported by libsndfile")
    parser.add_argument("output", help="Output WAV path")
    parser.add_argument("--rotation", type=float, default=8.0, help="Seconds per full orbit (0.5–120)")
    parser.add_argument("--wet", type=float, default=0.12, help="Reflection amount (0–0.35)")
    args = parser.parse_args()
    try:
        result = process_audio_file(
            args.input,
            args.output,
            SpatialAudioConfig(rotation_seconds=args.rotation, wet=args.wet),
        )
    except SpatialAudioError as exc:
        parser.error(str(exc))
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
