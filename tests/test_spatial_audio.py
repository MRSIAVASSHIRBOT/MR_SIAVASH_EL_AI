from __future__ import annotations

from io import BytesIO

import numpy as np
import pytest
import soundfile as sf

from el_ai.media.spatial_audio import (
    SpatialAudioConfig,
    SpatialAudioError,
    process_spatial_audio_bytes,
    render_spatial_audio,
)


def test_render_creates_stereo_output_and_respects_bounds():
    sample_rate = 16_000
    time = np.arange(sample_rate, dtype=np.float32) / sample_rate
    source = (0.2 * np.sin(2 * np.pi * 440 * time)).astype(np.float32)

    result = render_spatial_audio(source, sample_rate)

    assert result.shape == (sample_rate, 2)
    assert result.dtype == np.float32
    assert np.isfinite(result).all()
    assert float(np.max(np.abs(result))) <= 0.98


def test_render_moves_energy_between_channels():
    sample_rate = 16_000
    time = np.arange(sample_rate * 4, dtype=np.float32) / sample_rate
    source = (0.2 * np.sin(2 * np.pi * 330 * time)).astype(np.float32)

    result = render_spatial_audio(source, sample_rate, SpatialAudioConfig(wet=0))

    left_energy = float(np.mean(result[:sample_rate, 0] ** 2))
    right_energy = float(np.mean(result[:sample_rate, 1] ** 2))
    assert left_energy != pytest.approx(right_energy, abs=1e-4)


@pytest.mark.parametrize(
    "config",
    [
        SpatialAudioConfig(rotation_seconds=0.1),
        SpatialAudioConfig(rotation_seconds=121),
        SpatialAudioConfig(wet=-0.1),
        SpatialAudioConfig(wet=0.5),
        SpatialAudioConfig(max_duration_seconds=181),
    ],
)
def test_invalid_config_is_rejected(config):
    with pytest.raises(SpatialAudioError):
        render_spatial_audio(np.zeros(1000, dtype=np.float32), 16_000, config)


def test_invalid_audio_shapes_and_sample_rates_are_rejected():
    with pytest.raises(SpatialAudioError):
        render_spatial_audio(np.zeros((100, 3), dtype=np.float32), 16_000)
    with pytest.raises(SpatialAudioError):
        render_spatial_audio(np.zeros(100, dtype=np.float32), 1000)
    with pytest.raises(SpatialAudioError):
        render_spatial_audio(np.zeros(100, dtype=np.float32), 96_000)


def test_stereo_input_preserves_anti_phase_side_information():
    source = np.zeros((2000, 2), dtype=np.float32)
    source[:, 0] = 0.1
    source[:, 1] = -0.1

    result = render_spatial_audio(source, 16_000)

    assert result.shape == (2000, 2)
    assert np.isfinite(result).all()
    assert float(np.max(np.abs(result))) > 0.01
    assert not np.allclose(result[:, 0], result[:, 1])



def test_process_spatial_audio_bytes_returns_stereo_pcm16_wav():
    sample_rate = 16_000
    time_axis = np.arange(sample_rate // 2, dtype=np.float32) / sample_rate
    samples = (0.1 * np.sin(2 * np.pi * 440 * time_axis)).astype(np.float32)
    source = BytesIO()
    sf.write(source, samples, sample_rate, format="WAV", subtype="PCM_16")

    rendered = process_spatial_audio_bytes(source.getvalue())

    info = sf.info(BytesIO(rendered))
    assert rendered.startswith(b"RIFF") and rendered[8:12] == b"WAVE"
    assert info.channels == 2
    assert info.samplerate == sample_rate
    assert info.subtype == "PCM_16"


def test_process_spatial_audio_bytes_rejects_long_audio_before_rendering():
    sample_rate = 8_000
    source = BytesIO()
    sf.write(source, np.zeros(sample_rate * 91, dtype=np.float32), sample_rate, format="WAV")

    with pytest.raises(SpatialAudioError, match="duration"):
        process_spatial_audio_bytes(source.getvalue())



@pytest.mark.parametrize(
    "config",
    [
        SpatialAudioConfig(rotation_seconds=True),
        SpatialAudioConfig(wet=float("nan")),
        SpatialAudioConfig(max_duration_seconds=float("inf")),
        SpatialAudioConfig(max_input_bytes=1.5),
    ],
)
def test_invalid_config_types_and_non_finite_values_are_rejected(config):
    with pytest.raises(SpatialAudioError):
        render_spatial_audio(np.zeros(1000, dtype=np.float32), 16_000, config)


def test_process_spatial_audio_bytes_preflights_output_limit():
    sample_rate = 16_000
    source = BytesIO()
    sf.write(source, np.zeros(sample_rate, dtype=np.float32), sample_rate, format="WAV")

    with pytest.raises(SpatialAudioError, match="output limit"):
        process_spatial_audio_bytes(source.getvalue(), max_output_bytes=1000)


def test_process_spatial_audio_bytes_rejects_invalid_duration_limit_type():
    source = BytesIO()
    sf.write(source, np.zeros(100, dtype=np.float32), 16_000, format="WAV")

    with pytest.raises(SpatialAudioError, match="duration limit"):
        process_spatial_audio_bytes(source.getvalue(), max_duration_seconds=True)



def test_process_telegram_voice_ogg_opus_when_decoder_supports_it():
    available = sf.available_subtypes("OGG") or {}
    if "OPUS" not in available:
        pytest.skip("installed libsndfile build does not expose Ogg/Opus support")

    sample_rate = 48_000
    time_axis = np.arange(sample_rate // 2, dtype=np.float32) / sample_rate
    samples = (0.1 * np.sin(2 * np.pi * 440 * time_axis)).astype(np.float32)
    source = BytesIO()
    sf.write(source, samples, sample_rate, format="OGG", subtype="OPUS")

    rendered = process_spatial_audio_bytes(source.getvalue())

    info = sf.info(BytesIO(rendered))
    assert rendered.startswith(b"RIFF") and rendered[8:12] == b"WAVE"
    assert info.channels == 2
    assert info.samplerate == sample_rate


def test_pyav_fallback_decodes_ogg_when_soundfile_codec_is_unavailable(monkeypatch):
    import sys
    from types import SimpleNamespace

    class FakeFrame:
        sample_rate = 16_000

        def to_ndarray(self, *, format):
            assert format == "fltp"
            return np.full((1, 1600), 0.05, dtype=np.float32)

    class FakeStream:
        type = "audio"
        rate = 16_000

    class FakeContainer:
        streams = [FakeStream()]

        def decode(self, _stream):
            return [FakeFrame()]

        def close(self):
            return None

    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(
        open=lambda _source, mode: FakeContainer() if mode == "r" else None,
    ))
    monkeypatch.setattr(
        sf,
        "info",
        lambda _source: (_ for _ in ()).throw(RuntimeError("Opus decoder unavailable")),
    )

    rendered = process_spatial_audio_bytes(b"OggS" + b"bounded-test-payload")

    assert rendered.startswith(b"RIFF") and rendered[8:12] == b"WAVE"
    assert len(rendered) <= 20_000_000


def test_pyav_fallback_stops_before_decoding_past_duration_limit(monkeypatch):
    import sys
    from types import SimpleNamespace

    class FakeFrame:
        sample_rate = 8_000

        def to_ndarray(self, *, format):
            assert format == "fltp"
            return np.zeros((1, 8_000), dtype=np.float32)

    class FakeStream:
        type = "audio"
        rate = 8_000

    class FakeContainer:
        streams = [FakeStream()]

        def decode(self, _stream):
            return [FakeFrame(), FakeFrame()]

        def close(self):
            return None

    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(
        open=lambda _source, mode: FakeContainer() if mode == "r" else None,
    ))
    monkeypatch.setattr(
        sf,
        "info",
        lambda _source: (_ for _ in ()).throw(RuntimeError("Opus decoder unavailable")),
    )

    with pytest.raises(SpatialAudioError, match="duration"):
        process_spatial_audio_bytes(b"OggS" + b"bounded-test-payload", max_duration_seconds=1)
