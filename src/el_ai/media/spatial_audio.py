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


def _decode_audio_with_pyav(
    payload: bytes,
    *,
    max_duration_seconds: float,
    max_output_bytes: int,
) -> tuple[Any, int]:
    """Decode common Telegram codecs with PyAV while checking every frame bound."""
    import io

    try:
        import av
        import numpy as np
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError(
            "Install the audio extra with PyAV support: pip install 'mr-siavash-el-ai[audio]'"
        ) from exc

    container = None
    chunks: list[Any] = []
    total_frames = 0
    sample_rate: int | None = None
    try:
        container = av.open(io.BytesIO(payload), mode="r")
        audio_stream = next(
            (stream for stream in container.streams if stream.type == "audio"),
            None,
        )
        if audio_stream is None:
            raise SpatialAudioError("audio container has no audio stream")

        for frame in container.decode(audio_stream):
            frame_rate = frame.sample_rate or audio_stream.rate
            if isinstance(frame_rate, bool) or not isinstance(frame_rate, int):
                raise SpatialAudioError("decoded audio sample rate is invalid")
            if not 8000 <= frame_rate <= 48000:
                raise SpatialAudioError("audio sample rate must be between 8000 and 48000 Hz")
            if sample_rate is None:
                sample_rate = frame_rate
            elif sample_rate != frame_rate:
                raise SpatialAudioError("audio sample rate changed during decoding")

            planar = np.asarray(frame.to_ndarray(format="fltp"), dtype=np.float32)
            if planar.ndim == 1:
                planar = planar.reshape(1, -1)
            if planar.ndim != 2 or planar.shape[0] not in (1, 2) or planar.shape[1] < 1:
                raise SpatialAudioError("only mono and stereo audio are supported")
            total_frames += int(planar.shape[1])
            if total_frames / sample_rate > max_duration_seconds:
                raise SpatialAudioError("audio duration exceeds the 90-second processing limit")
            if total_frames * 4 + 44 > max_output_bytes:
                raise SpatialAudioError("rendered WAV would exceed the configured output limit")
            chunks.append(planar.T.copy())

        if not chunks or sample_rate is None:
            raise SpatialAudioError("audio stream decoded no samples")
        return np.concatenate(chunks, axis=0), sample_rate
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("audio format is not supported by the installed decoder") from exc
    finally:
        if container is not None:
            container.close()


def process_spatial_audio_bytes(
    payload: bytes,
    config: SpatialAudioConfig | None = None,
    *,
    max_input_bytes: int = 20_000_000,
    max_output_bytes: int = 20_000_000,
    max_duration_seconds: float = 90.0,
) -> bytes:
    """Process a bounded WAV/FLAC/OGG/MP3/M4A payload into stereo PCM-16 WAV."""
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
    is_m4a = (
        len(payload) >= 12
        and payload[4:8] == b"ftyp"
        and payload[8:12] in {b"M4A ", b"M4B ", b"M4P ", b"F4A ", b"F4B "}
    )
    if not (is_wav or is_flac or is_ogg or is_mp3 or is_m4a):
        raise SpatialAudioError("supported audio signatures are WAV, FLAC, OGG, MP3 and M4A")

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
        if info.frames * 4 + 44 > max_output_bytes:
            raise SpatialAudioError("rendered WAV would exceed the configured output limit")
        source.seek(0)
        samples, sample_rate = sf.read(source, dtype="float32", always_2d=True)
    except SpatialAudioError:
        raise
    except Exception:
        # SoundFile builds differ in OGG/Opus and MPEG-4 support. PyAV supplies
        # a consistent FFmpeg decoder for Telegram voice and M4A audio uploads.
        samples, sample_rate = _decode_audio_with_pyav(
            payload,
            max_duration_seconds=float(max_duration_seconds),
            max_output_bytes=max_output_bytes,
        )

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



@dataclass(frozen=True, slots=True)
class HRTFConfig:
    """Configuration for measured-HRIR rendering from a SOFA file."""

    rotation_seconds: float = 8.0
    start_azimuth_degrees: float = 0.0
    elevation_degrees: float = 0.0
    block_size: int = 1024
    max_duration_seconds: float = 180.0
    max_input_bytes: int = 100 * 1024 * 1024
    max_sofa_bytes: int = 256 * 1024 * 1024
    max_output_bytes: int = 200 * 1024 * 1024
    max_measurements: int = 100_000
    max_hrir_samples: int = 16_384
    max_hrir_memory_bytes: int = 512 * 1024 * 1024

    def validate(self) -> None:
        numeric_values = (
            self.rotation_seconds,
            self.start_azimuth_degrees,
            self.elevation_degrees,
            self.max_duration_seconds,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in numeric_values
        ):
            raise SpatialAudioError("HRTF configuration values must be finite numbers")
        if not 0.5 <= self.rotation_seconds <= 120:
            raise SpatialAudioError("HRTF rotation must be between 0.5 and 120 seconds")
        if not -180 <= self.start_azimuth_degrees <= 180:
            raise SpatialAudioError("HRTF start azimuth must be between -180 and 180 degrees")
        if not -90 <= self.elevation_degrees <= 90:
            raise SpatialAudioError("HRTF elevation must be between -90 and 90 degrees")
        if not 1 <= self.max_duration_seconds <= 180:
            raise SpatialAudioError("HRTF duration must be between 1 and 180 seconds")
        if (
            isinstance(self.block_size, bool)
            or not isinstance(self.block_size, int)
            or not 64 <= self.block_size <= 4096
            or self.block_size & (self.block_size - 1)
        ):
            raise SpatialAudioError("HRTF block size must be a power of two from 64 to 4096")
        integer_limits = (
            self.max_input_bytes,
            self.max_sofa_bytes,
            self.max_output_bytes,
            self.max_measurements,
            self.max_hrir_samples,
            self.max_hrir_memory_bytes,
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in integer_limits):
            raise SpatialAudioError("HRTF resource limits must be positive integers")
        if (
            self.max_input_bytes > 1024 * 1024 * 1024
            or self.max_sofa_bytes > 512 * 1024 * 1024
            or self.max_output_bytes > 1024 * 1024 * 1024
            or self.max_measurements > 100_000
            or self.max_hrir_samples > 16_384
            or self.max_hrir_memory_bytes > 512 * 1024 * 1024
        ):
            raise SpatialAudioError("HRTF resource limits exceed the hard maximum")


@dataclass(frozen=True, slots=True)
class _SofaHrtfData:
    """Validated HRIR measurements in SOFA spherical coordinates."""

    impulse_responses: Any  # (measurements, ears, samples), left ear then right ear
    source_positions: Any  # (measurements, 3): azimuth, elevation, radius
    sampling_rate: int


def _sofa_text(value: Any) -> str:
    """Normalize scalar string attributes exposed by sofar."""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    if hasattr(value, "item"):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    return str(value).strip()


def load_sofa_hrtf(
    sofa_path: str | Path,
    *,
    max_file_bytes: int = 256 * 1024 * 1024,
    max_measurements: int = 100_000,
    max_hrir_samples: int = 16_384,
    max_hrir_memory_bytes: int = 512 * 1024 * 1024,
) -> _SofaHrtfData:
    """Load and validate a SimpleFreeFieldHRIR SOFA file.

    SOFA files are supplied by the caller; no HRTF dataset is downloaded or bundled.
    """
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError("Install the HRTF extra: pip install 'mr-siavash-el-ai[hrtf]'") from exc

    path = Path(sofa_path)
    if not path.is_file():
        raise SpatialAudioError("SOFA HRTF file does not exist")
    if (
        isinstance(max_file_bytes, bool)
        or not isinstance(max_file_bytes, int)
        or max_file_bytes < 1
        or isinstance(max_measurements, bool)
        or not isinstance(max_measurements, int)
        or max_measurements < 1
        or isinstance(max_hrir_samples, bool)
        or not isinstance(max_hrir_samples, int)
        or max_hrir_samples < 1
        or max_file_bytes > 512 * 1024 * 1024
        or max_measurements > 100_000
        or max_hrir_samples > 16_384
        or isinstance(max_hrir_memory_bytes, bool)
        or not isinstance(max_hrir_memory_bytes, int)
        or not 1 <= max_hrir_memory_bytes <= 512 * 1024 * 1024
    ):
        raise SpatialAudioError("SOFA resource limits are invalid")
    if path.stat().st_size > max_file_bytes:
        raise SpatialAudioError("SOFA file exceeds the configured size limit")

    try:
        import sofar
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError("Install the HRTF extra: pip install 'mr-siavash-el-ai[hrtf]'") from exc

    try:
        sofa = sofar.read_sofa(str(path), verify=True, verbose=False)
        convention = _sofa_text(getattr(sofa, "GLOBAL_SOFAConventions", ""))
        data_type = _sofa_text(getattr(sofa, "GLOBAL_DataType", ""))
        position_type = _sofa_text(getattr(sofa, "SourcePosition_Type", ""))
        position_units = _sofa_text(getattr(sofa, "SourcePosition_Units", ""))
        receiver_type = _sofa_text(getattr(sofa, "ReceiverPosition_Type", ""))
        receiver_units = _sofa_text(getattr(sofa, "ReceiverPosition_Units", ""))
        if convention.casefold() != "simplefreefieldhrir":
            raise SpatialAudioError("SOFA convention must be SimpleFreeFieldHRIR")
        if data_type.casefold() != "fir":
            raise SpatialAudioError("SOFA DataType must be FIR")
        if position_type.casefold() != "spherical":
            raise SpatialAudioError("SOFA SourcePosition must use spherical coordinates")
        units = [item.strip().casefold() for item in position_units.split(",")]
        if len(units) != 3 or units[0] != "degree" or units[1] != "degree":
            raise SpatialAudioError("SOFA source positions must use degree, degree, distance units")
        if receiver_type.casefold() != "cartesian":
            raise SpatialAudioError("SOFA ReceiverPosition must use cartesian coordinates")
        if receiver_units.casefold() not in {"metre", "meter"}:
            raise SpatialAudioError("SOFA ReceiverPosition units must be metres")

        raw_ir = getattr(sofa, "Data_IR", None)
        if raw_ir is None:
            raise SpatialAudioError("SOFA file does not contain Data_IR")
        # Inspect the array shape before making a float32 copy. The SOFA reader
        # necessarily opens the dataset, but this prevents an additional
        # oversized allocation when a file contains an unreasonable HRIR bank.
        raw_shape = getattr(raw_ir, "shape", None)
        if (
            raw_shape is None
            or len(raw_shape) != 3
            or raw_shape[1] != 2
            or not 1 <= raw_shape[0] <= max_measurements
            or not 1 <= raw_shape[2] <= max_hrir_samples
        ):
            raise SpatialAudioError("SOFA Data_IR dimensions exceed the configured limits")
        raw_itemsize = getattr(getattr(raw_ir, "dtype", None), "itemsize", 8)
        estimated_raw_bytes = int(raw_shape[0]) * int(raw_shape[1]) * int(raw_shape[2]) * int(raw_itemsize)
        estimated_float32_bytes = int(raw_shape[0]) * int(raw_shape[1]) * int(raw_shape[2]) * 4
        if max(estimated_raw_bytes, estimated_float32_bytes) > max_hrir_memory_bytes:
            raise SpatialAudioError("SOFA HRIR bank exceeds the configured memory limit")
        if np.ma.isMaskedArray(raw_ir) and np.ma.getmaskarray(raw_ir).any():
            raise SpatialAudioError("SOFA Data_IR contains masked or missing samples")
        impulse_responses = np.asarray(raw_ir, dtype=np.float32)
        source_positions = np.asarray(getattr(sofa, "SourcePosition", None), dtype=np.float64)
        receiver_positions = np.asarray(getattr(sofa, "ReceiverPosition", None), dtype=np.float64)
        raw_rate = np.asarray(getattr(sofa, "Data_SamplingRate", None), dtype=np.float64).reshape(-1)

        if impulse_responses.ndim != 3 or impulse_responses.shape[1] != 2:
            raise SpatialAudioError("SOFA Data_IR must have shape (measurements, 2 ears, samples)")
        measurements, _ears, sample_count = impulse_responses.shape
        if not 1 <= measurements <= max_measurements:
            raise SpatialAudioError("SOFA measurement count exceeds the configured limit")
        if not 1 <= sample_count <= max_hrir_samples:
            raise SpatialAudioError("SOFA HRIR length exceeds the configured limit")
        if source_positions.ndim == 1:
            source_positions = source_positions.reshape(1, -1)
        if source_positions.shape != (measurements, 3):
            raise SpatialAudioError("SOFA SourcePosition must have shape (measurements, 3)")
        if not np.isfinite(source_positions).all() or not np.isfinite(impulse_responses).all():
            raise SpatialAudioError("SOFA file contains non-finite HRIR or position values")
        if np.any(np.abs(source_positions[:, 1]) > 90) or np.any(source_positions[:, 2] <= 0):
            raise SpatialAudioError("SOFA source elevation or radius is outside supported bounds")
        if raw_rate.size not in {1, measurements} or not np.isfinite(raw_rate).all():
            raise SpatialAudioError("SOFA sampling rate metadata is invalid")
        if np.any(raw_rate != raw_rate[0]) or raw_rate[0] < 8000 or raw_rate[0] > 192000:
            raise SpatialAudioError("SOFA must use one uniform sampling rate between 8 and 192 kHz")
        sofa_sample_rate = int(round(float(raw_rate[0])))
        if abs(float(raw_rate[0]) - sofa_sample_rate) > 1e-6:
            raise SpatialAudioError("SOFA sampling rate must be a whole number of hertz")

        receiver_positions = np.squeeze(receiver_positions)
        if receiver_positions.shape != (2, 3) or not np.isfinite(receiver_positions).all():
            raise SpatialAudioError("SOFA must define two cartesian ear receiver positions")
        # In the SOFA SimpleFreeFieldHRIR frame, positive y is the left receiver
        # and negative y is the right receiver.
        y_positions = receiver_positions[:, 1]
        if y_positions[0] * y_positions[1] >= 0 or np.min(np.abs(y_positions)) < 1e-5:
            raise SpatialAudioError("SOFA receiver positions must distinguish left (+y) and right (-y) ears")
        left_index = int(np.argmax(y_positions))
        right_index = int(np.argmin(y_positions))
        impulse_responses = impulse_responses[:, [left_index, right_index], :]

        raw_delay = getattr(sofa, "Data_Delay", None)
        if raw_delay is not None:
            delays = np.asarray(raw_delay, dtype=np.float64)
            delays = np.squeeze(delays)
            if delays.ndim == 0:
                delays = np.full((measurements, 2), float(delays), dtype=np.float64)
            elif delays.shape == (2,):
                delays = np.broadcast_to(delays, (measurements, 2)).copy()
            elif delays.shape == (measurements, 2):
                delays = delays.copy()
            else:
                raise SpatialAudioError("SOFA Data_Delay must be scalar or shaped (measurements, 2)")
            delays = delays[:, [left_index, right_index]]
            if not np.isfinite(delays).all():
                raise SpatialAudioError("SOFA Data_Delay contains non-finite values")
            # Data.Delay is defined in samples. Shift all responses by a shared
            # offset so negative values are represented without losing alignment.
            delays -= min(0.0, float(np.min(delays)))
            max_delay = float(np.max(delays))
            if max_delay > max_hrir_samples:
                raise SpatialAudioError("SOFA Data_Delay exceeds the configured HRIR limit")
            output_length = sample_count + int(math.ceil(max_delay))
            if output_length > max_hrir_samples:
                raise SpatialAudioError("SOFA HRIR plus Data_Delay exceeds the configured HRIR limit")
            aligned = np.zeros((measurements, 2, output_length), dtype=np.float32)
            sample_axis = np.arange(sample_count, dtype=np.float64)
            output_axis = np.arange(output_length, dtype=np.float64)
            for measurement in range(measurements):
                for ear in range(2):
                    positions = output_axis - delays[measurement, ear]
                    aligned[measurement, ear] = np.interp(
                        positions,
                        sample_axis,
                        impulse_responses[measurement, ear],
                        left=0.0,
                        right=0.0,
                    )
            impulse_responses = aligned
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("SOFA file could not be read or validated") from exc

    return _SofaHrtfData(
        impulse_responses=impulse_responses,
        source_positions=source_positions,
        sampling_rate=sofa_sample_rate,
    )


def _direction_vector(azimuth_degrees: float, elevation_degrees: float, numpy: Any) -> Any:
    azimuth = numpy.deg2rad(azimuth_degrees)
    elevation = numpy.deg2rad(elevation_degrees)
    cos_elevation = numpy.cos(elevation)
    return numpy.asarray(
        [
            cos_elevation * numpy.cos(azimuth),
            cos_elevation * numpy.sin(azimuth),
            numpy.sin(elevation),
        ],
        dtype=numpy.float64,
    )


def _interpolate_hrir(
    tree: Any,
    direction: Any,
    impulse_responses: Any,
    numpy: Any,
) -> Any:
    """Interpolate three nearby measurements using inverse squared angular distance."""
    distances, indices = tree.query(direction, k=min(3, impulse_responses.shape[0]))
    distances = numpy.atleast_1d(distances).astype(numpy.float64)
    indices = numpy.atleast_1d(indices).astype(numpy.int64)
    if distances[0] < 1e-8:
        weights = numpy.zeros_like(distances)
        weights[0] = 1.0
    else:
        inverse = 1.0 / numpy.maximum(distances, 1e-4) ** 2
        weights = inverse / inverse.sum()
    return numpy.tensordot(weights, impulse_responses[indices], axes=(0, 0))


def _convolve_hrir_block(samples: Any, hrir: Any, numpy: Any) -> Any:
    """Linear FFT convolution of one audio block with two ear impulse responses."""
    output_length = samples.size + hrir.shape[-1] - 1
    fft_size = 1 << (output_length - 1).bit_length()
    source_spectrum = numpy.fft.rfft(samples, n=fft_size)
    filter_spectrum = numpy.fft.rfft(hrir, n=fft_size, axis=-1)
    convolved = numpy.fft.irfft(filter_spectrum * source_spectrum[numpy.newaxis, :], n=fft_size, axis=-1)
    return convolved[:, :output_length]


def _render_with_sofa_data(
    samples: Any,
    sample_rate: int,
    sofa_data: _SofaHrtfData,
    config: HRTFConfig,
) -> Any:
    try:
        import numpy as np
        from scipy.signal import resample_poly
        from scipy.spatial import cKDTree
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError("Install the HRTF extra: pip install 'mr-siavash-el-ai[hrtf]'") from exc

    config.validate()
    audio = np.asarray(samples, dtype=np.float32)
    if audio.ndim == 1:
        audio = audio[:, np.newaxis]
    if audio.ndim != 2 or audio.shape[1] not in (1, 2) or audio.shape[0] == 0:
        raise SpatialAudioError("HRTF input must be non-empty mono or stereo audio")
    if (
        isinstance(sample_rate, bool)
        or not isinstance(sample_rate, int)
        or not 8000 <= sample_rate <= 48000
    ):
        raise SpatialAudioError("HRTF audio sample rate must be an integer from 8000 to 48000 Hz")
    if audio.shape[0] / sample_rate > config.max_duration_seconds:
        raise SpatialAudioError("HRTF input exceeds the configured duration limit")
    if not np.isfinite(audio).all():
        raise SpatialAudioError("HRTF input contains NaN or infinite samples")

    if audio.shape[1] == 1:
        mono = audio[:, 0]
        side = np.zeros_like(mono)
    else:
        mono = (audio[:, 0] + audio[:, 1]) * 0.5
        side = (audio[:, 0] - audio[:, 1]) * 0.5

    hrirs = sofa_data.impulse_responses
    resampled_length = int(math.ceil(hrirs.shape[-1] * sample_rate / sofa_data.sampling_rate))
    estimated_hrir_memory = int(hrirs.shape[0]) * 2 * resampled_length * 4
    if estimated_hrir_memory > config.max_hrir_memory_bytes:
        raise SpatialAudioError("Resampled SOFA HRIR bank exceeds the configured memory limit")
    if sofa_data.sampling_rate != sample_rate:
        divisor = math.gcd(sofa_data.sampling_rate, sample_rate)
        hrirs = resample_poly(
            hrirs,
            sample_rate // divisor,
            sofa_data.sampling_rate // divisor,
            axis=-1,
        ).astype(np.float32, copy=False)
    if hrirs.shape[-1] > config.max_hrir_samples * 4:
        raise SpatialAudioError("Resampled SOFA HRIR length exceeds the processing limit")

    source_positions = sofa_data.source_positions
    azimuth = np.deg2rad(source_positions[:, 0])
    elevation = np.deg2rad(source_positions[:, 1])
    cos_elevation = np.cos(elevation)
    direction_vectors = np.column_stack(
        (
            cos_elevation * np.cos(azimuth),
            cos_elevation * np.sin(azimuth),
            np.sin(elevation),
        )
    )
    tree = cKDTree(direction_vectors)
    filter_length = int(hrirs.shape[-1])
    output_length = audio.shape[0] + filter_length - 1
    output = np.zeros((output_length, 2), dtype=np.float32)

    for start in range(0, mono.size, config.block_size):
        stop = min(start + config.block_size, mono.size)
        block = mono[start:stop]
        start_time = start / sample_rate
        end_time = stop / sample_rate
        start_azimuth = (
            config.start_azimuth_degrees + 360.0 * start_time / config.rotation_seconds + 180.0
        ) % 360.0 - 180.0
        end_azimuth = (
            config.start_azimuth_degrees + 360.0 * end_time / config.rotation_seconds + 180.0
        ) % 360.0 - 180.0
        start_direction = _direction_vector(start_azimuth, config.elevation_degrees, np)
        end_direction = _direction_vector(end_azimuth, config.elevation_degrees, np)
        start_hrir = _interpolate_hrir(tree, start_direction, hrirs, np)
        end_hrir = _interpolate_hrir(tree, end_direction, hrirs, np)
        start_convolution = _convolve_hrir_block(block, start_hrir, np)
        end_convolution = _convolve_hrir_block(block, end_hrir, np)

        count = stop - start
        crossfade = np.linspace(0.0, 1.0, count, dtype=np.float32)
        output[start:stop, 0] += (
            start_convolution[0, :count] * (1.0 - crossfade)
            + end_convolution[0, :count] * crossfade
            + side[start:stop] * 0.5
        )
        output[start:stop, 1] += (
            start_convolution[1, :count] * (1.0 - crossfade)
            + end_convolution[1, :count] * crossfade
            - side[start:stop] * 0.5
        )
        if filter_length > 1:
            output[stop:stop + filter_length - 1, 0] += end_convolution[0, count:]
            output[stop:stop + filter_length - 1, 1] += end_convolution[1, count:]

    peak = float(np.max(np.abs(output)))
    if peak > 0.98:
        output *= 0.98 / peak
    return np.clip(output, -1.0, 1.0)


def render_hrtf_spatial_audio(
    samples: Any,
    sample_rate: int,
    sofa_path: str | Path,
    config: HRTFConfig | None = None,
) -> Any:
    """Render a moving binaural signal using measured HRIRs from a SOFA file."""
    settings = config or HRTFConfig()
    settings.validate()
    sofa_data = load_sofa_hrtf(
        sofa_path,
        max_file_bytes=settings.max_sofa_bytes,
        max_measurements=settings.max_measurements,
        max_hrir_samples=settings.max_hrir_samples,
        max_hrir_memory_bytes=settings.max_hrir_memory_bytes,
    )
    return _render_with_sofa_data(samples, sample_rate, sofa_data, settings)


def process_hrtf_audio_file(
    input_path: str | Path,
    output_path: str | Path,
    sofa_path: str | Path,
    config: HRTFConfig | None = None,
) -> dict[str, object]:
    """Render a bounded audio file through measured SOFA HRIRs and write stereo WAV."""
    try:
        import soundfile as sf
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError("Install the HRTF extra: pip install 'mr-siavash-el-ai[hrtf]'") from exc

    settings = config or HRTFConfig()
    settings.validate()
    source = Path(input_path)
    destination = Path(output_path)
    sofa_source = Path(sofa_path)
    if not source.is_file():
        raise SpatialAudioError("input audio file does not exist")
    if source.resolve() == destination.resolve() or sofa_source.resolve() == destination.resolve():
        raise SpatialAudioError("output path must differ from both input and SOFA files")
    if source.stat().st_size > settings.max_input_bytes:
        raise SpatialAudioError("input audio file exceeds the configured size limit")

    try:
        info = sf.info(str(source))
    except Exception as exc:
        raise SpatialAudioError("input format is not supported by the installed audio decoder") from exc
    if info.channels not in (1, 2) or not 8000 <= info.samplerate <= 48000:
        raise SpatialAudioError("HRTF input must be mono/stereo audio sampled from 8 to 48 kHz")
    if info.duration <= 0 or info.duration > settings.max_duration_seconds:
        raise SpatialAudioError("HRTF input exceeds the configured duration limit")

    sofa_data = load_sofa_hrtf(
        sofa_source,
        max_file_bytes=settings.max_sofa_bytes,
        max_measurements=settings.max_measurements,
        max_hrir_samples=settings.max_hrir_samples,
        max_hrir_memory_bytes=settings.max_hrir_memory_bytes,
    )
    estimated_hrir_length = int(
        math.ceil(
            sofa_data.impulse_responses.shape[-1]
            * info.samplerate
            / sofa_data.sampling_rate
        )
    )
    estimated_output_bytes = (info.frames + estimated_hrir_length) * 4 + 44
    if estimated_output_bytes > settings.max_output_bytes:
        raise SpatialAudioError("HRTF output would exceed the configured size limit")

    try:
        samples, sample_rate = sf.read(str(source), dtype="float32", always_2d=True)
        rendered = _render_with_sofa_data(samples, int(sample_rate), sofa_data, settings)
        output_bytes = int(rendered.shape[0]) * 4 + 44
        if output_bytes > settings.max_output_bytes:
            raise SpatialAudioError("HRTF output exceeds the configured size limit")
        destination.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(destination), rendered, int(sample_rate), format="WAV", subtype="PCM_16")
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("HRTF processing or WAV output failed") from exc

    return {
        "input": source.name,
        "output": destination.name,
        "sofa": sofa_source.name,
        "sample_rate": int(sample_rate),
        "duration_seconds": round(rendered.shape[0] / sample_rate, 3),
        "channels": 2,
        "format": "WAV/PCM_16",
        "rendering": "SOFA HRIR interpolation",
        "rotation_seconds": settings.rotation_seconds,
        "elevation_degrees": settings.elevation_degrees,
        "block_size": settings.block_size,
    }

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



def process_hrtf_audio_bytes(
    payload: bytes,
    sofa_path: str | Path,
    config: HRTFConfig | None = None,
) -> bytes:
    """Process one bounded audio payload with measured SOFA HRIRs into PCM-16 WAV."""
    import io

    try:
        import soundfile as sf
    except ImportError as exc:  # pragma: no cover
        raise SpatialAudioError("Install the HRTF extra: pip install 'mr-siavash-el-ai[hrtf]'") from exc

    settings = config or HRTFConfig(
        max_duration_seconds=90.0,
        max_input_bytes=20_000_000,
        max_output_bytes=20_000_000,
        max_hrir_memory_bytes=256 * 1024 * 1024,
    )
    settings.validate()
    if not isinstance(payload, bytes) or not payload:
        raise SpatialAudioError("audio payload is empty or invalid")
    if len(payload) > min(settings.max_input_bytes, 20_000_000):
        raise SpatialAudioError("audio payload exceeds the configured Telegram input limit")
    is_wav = len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WAVE"
    is_flac = payload.startswith(b"fLaC")
    is_ogg = payload.startswith(b"OggS")
    is_mp3 = payload.startswith(b"ID3") or (
        len(payload) >= 2 and payload[0] == 0xFF and (payload[1] & 0xE0) == 0xE0
    )
    if not (is_wav or is_flac or is_ogg or is_mp3):
        raise SpatialAudioError("supported audio signatures are WAV, FLAC, OGG and MP3")

    source = io.BytesIO(payload)
    try:
        info = sf.info(source)
        if info.channels not in (1, 2) or not 8000 <= info.samplerate <= 48000:
            raise SpatialAudioError("HRTF input must be mono/stereo audio sampled from 8 to 48 kHz")
        if info.duration <= 0 or info.duration > min(settings.max_duration_seconds, 90.0):
            raise SpatialAudioError("HRTF input exceeds the 90-second Telegram duration limit")
        if isinstance(info.frames, bool) or not isinstance(info.frames, int) or info.frames < 1:
            raise SpatialAudioError("HRTF audio frame count is invalid")
        sofa_data = load_sofa_hrtf(
            sofa_path,
            max_file_bytes=settings.max_sofa_bytes,
            max_measurements=settings.max_measurements,
            max_hrir_samples=settings.max_hrir_samples,
            max_hrir_memory_bytes=settings.max_hrir_memory_bytes,
        )
        estimated_hrir_length = int(
            math.ceil(
                sofa_data.impulse_responses.shape[-1]
                * info.samplerate
                / sofa_data.sampling_rate
            )
        )
        estimated_output_bytes = (info.frames + estimated_hrir_length) * 4 + 44
        if estimated_output_bytes > min(settings.max_output_bytes, 20_000_000):
            raise SpatialAudioError("HRTF output would exceed the 20 MB Telegram output limit")
        source.seek(0)
        samples, sample_rate = sf.read(source, dtype="float32", always_2d=True)
        rendered = _render_with_sofa_data(samples, int(sample_rate), sofa_data, settings)
    except SpatialAudioError:
        raise
    except Exception as exc:
        raise SpatialAudioError("HRTF audio decoding or processing failed") from exc

    output = io.BytesIO()
    try:
        sf.write(output, rendered, int(sample_rate), format="WAV", subtype="PCM_16")
    except Exception as exc:
        raise SpatialAudioError("HRTF WAV encoding failed") from exc
    result = output.getvalue()
    if not result or len(result) > min(settings.max_output_bytes, 20_000_000):
        raise SpatialAudioError("HRTF WAV output exceeds the configured Telegram output limit")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a moving stereo spatial-audio WAV file.")
    parser.add_argument("input", help="Input audio file supported by libsndfile")
    parser.add_argument("output", help="Output WAV path")
    parser.add_argument("--rotation", type=float, default=8.0, help="Seconds per full orbit (0.5–120)")
    parser.add_argument("--wet", type=float, default=0.12, help="Reflection amount for the cue-based mode (0–0.35)")
    parser.add_argument("--sofa", help="Optional SimpleFreeFieldHRIR SOFA file for measured HRTF rendering")
    parser.add_argument("--azimuth", type=float, default=0.0, help="Starting SOFA azimuth in degrees (-180–180)")
    parser.add_argument("--elevation", type=float, default=0.0, help="Fixed SOFA elevation in degrees (-90–90)")
    args = parser.parse_args()
    try:
        if args.sofa:
            result = process_hrtf_audio_file(
                args.input,
                args.output,
                args.sofa,
                HRTFConfig(
                    rotation_seconds=args.rotation,
                    start_azimuth_degrees=args.azimuth,
                    elevation_degrees=args.elevation,
                ),
            )
        else:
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
