from __future__ import annotations

import numpy as np
import pytest

from el_ai.media.spatial_audio import (
    SpatialAudioConfig,
    SpatialAudioError,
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


def test_stereo_input_is_downmixed_to_a_stable_stereo_render():
    source = np.zeros((2000, 2), dtype=np.float32)
    source[:, 0] = 0.1
    source[:, 1] = -0.1

    result = render_spatial_audio(source, 16_000)

    assert result.shape == (2000, 2)
    assert np.isfinite(result).all()
