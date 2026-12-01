from __future__ import annotations

from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from el_ai.media.spatial_audio import (
    HRTFConfig,
    SpatialAudioError,
    load_sofa_hrtf,
    render_hrtf_spatial_audio,
)


def _fake_sofa_module(
    *,
    convention: str = "SimpleFreeFieldHRIR",
    data_type: str = "FIR",
    source_type: str = "spherical",
    positions: np.ndarray | None = None,
    delays: np.ndarray | None = None,
) -> ModuleType:
    module = ModuleType("sofar")
    directions = positions if positions is not None else np.asarray(
        [[0, 0, 1], [90, 0, 1], [180, 0, 1], [-90, 0, 1]],
        dtype=np.float64,
    )
    impulse_responses = np.zeros((len(directions), 2, 32), dtype=np.float32)
    impulse_responses[:, 0, 0] = 1.0
    impulse_responses[:, 1, 0] = 0.8
    sofa = SimpleNamespace(
        GLOBAL_SOFAConventions=convention,
        GLOBAL_DataType=data_type,
        SourcePosition_Type=source_type,
        SourcePosition_Units="degree, degree, metre",
        ReceiverPosition_Type="cartesian",
        ReceiverPosition_Units="metre",
        ReceiverPosition=np.asarray([[0, 0.09, 0], [0, -0.09, 0]], dtype=np.float64),
        SourcePosition=directions,
        Data_IR=impulse_responses,
        Data_SamplingRate=16_000,
        Data_Delay=delays if delays is not None else np.zeros((len(directions), 2)),
    )
    module.read_sofa = lambda *_args, **_kwargs: sofa
    return module


def _install_fake_sofa(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> None:
    monkeypatch.setitem(__import__("sys").modules, "sofar", module)


def test_load_sofa_hrtf_validates_convention_and_orders_left_right_ears(
    tmp_path, monkeypatch
):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    fake = _fake_sofa_module()
    # Reverse the receiver order to verify metadata-based ear mapping.
    fake_sofa = fake.read_sofa()
    fake_sofa.ReceiverPosition = fake_sofa.ReceiverPosition[::-1]
    fake_sofa.Data_IR = fake_sofa.Data_IR[:, ::-1, :]
    _install_fake_sofa(monkeypatch, fake)

    loaded = load_sofa_hrtf(sofa_path)

    assert loaded.impulse_responses.shape == (4, 2, 32)
    assert np.allclose(loaded.impulse_responses[:, 0, 0], 1.0)
    assert np.allclose(loaded.impulse_responses[:, 1, 0], 0.8)
    assert loaded.sampling_rate == 16_000


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"convention": "GeneralFIR"}, "SimpleFreeFieldHRIR"),
        ({"data_type": "TF"}, "DataType must be FIR"),
        ({"source_type": "cartesian"}, "spherical coordinates"),
    ],
)
def test_load_sofa_hrtf_rejects_unsupported_conventions(
    tmp_path, monkeypatch, kwargs, message
):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    _install_fake_sofa(monkeypatch, _fake_sofa_module(**kwargs))

    with pytest.raises(SpatialAudioError, match=message):
        load_sofa_hrtf(sofa_path)


def test_load_sofa_hrtf_applies_sofa_data_delay(tmp_path, monkeypatch):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    delays = np.zeros((4, 2), dtype=np.float64)
    delays[:, 0] = 1.5
    delays[:, 1] = 0.0
    _install_fake_sofa(monkeypatch, _fake_sofa_module(delays=delays))

    loaded = load_sofa_hrtf(sofa_path)

    assert loaded.impulse_responses.shape == (4, 2, 34)
    assert loaded.impulse_responses[0, 0, 0] == pytest.approx(0.0)
    assert loaded.impulse_responses[0, 0, 2] == pytest.approx(0.5, abs=1e-6)


def test_render_hrtf_spatial_audio_uses_measured_filters_and_returns_tail(
    tmp_path, monkeypatch
):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    _install_fake_sofa(monkeypatch, _fake_sofa_module())

    sample_rate = 16_000
    source = np.zeros((2048, 1), dtype=np.float32)
    source[0, 0] = 0.5
    rendered = render_hrtf_spatial_audio(
        source,
        sample_rate,
        sofa_path,
        HRTFConfig(rotation_seconds=4.0, block_size=256),
    )

    assert rendered.shape == (2048 + 31, 2)
    assert rendered.dtype == np.float32
    assert np.isfinite(rendered).all()
    assert float(np.max(np.abs(rendered))) > 0.1


@pytest.mark.parametrize(
    "config",
    [
        HRTFConfig(rotation_seconds=0.1),
        HRTFConfig(elevation_degrees=91),
        HRTFConfig(start_azimuth_degrees=181),
        HRTFConfig(block_size=1000),
        HRTFConfig(max_sofa_bytes=0),
    ],
)
def test_invalid_hrtf_config_is_rejected(config):
    with pytest.raises(SpatialAudioError):
        config.validate()


def test_load_sofa_hrtf_rejects_file_size_over_limit(tmp_path, monkeypatch):
    sofa_path = tmp_path / "too-large.sofa"
    sofa_path.write_bytes(b"SOFA" * 10)
    _install_fake_sofa(monkeypatch, _fake_sofa_module())

    with pytest.raises(SpatialAudioError, match="size limit"):
        load_sofa_hrtf(sofa_path, max_file_bytes=8)


def test_render_hrtf_spatial_audio_resamples_hrir_to_source_rate(tmp_path, monkeypatch):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    _install_fake_sofa(monkeypatch, _fake_sofa_module())
    source = np.zeros(1024, dtype=np.float32)
    source[0] = 1.0

    rendered = render_hrtf_spatial_audio(
        source,
        32_000,
        sofa_path,
        HRTFConfig(rotation_seconds=4, block_size=256),
    )

    assert rendered.shape[1] == 2
    assert rendered.shape[0] > source.size
    assert np.isfinite(rendered).all()



def test_process_hrtf_audio_file_writes_stereo_pcm16_wav(
    tmp_path, monkeypatch
):
    import soundfile as sf

    from el_ai.media.spatial_audio import process_hrtf_audio_file

    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    _install_fake_sofa(monkeypatch, _fake_sofa_module())

    source_path = tmp_path / "input.wav"
    destination = tmp_path / "output.wav"
    samples = np.zeros(2048, dtype=np.float32)
    samples[0] = 0.25
    sf.write(source_path, samples, 16_000, format="WAV", subtype="PCM_16")

    result = process_hrtf_audio_file(
        source_path,
        destination,
        sofa_path,
        HRTFConfig(rotation_seconds=4, block_size=256),
    )

    info = sf.info(str(destination))
    assert result["rendering"] == "SOFA HRIR interpolation"
    assert result["channels"] == 2
    assert info.channels == 2
    assert info.samplerate == 16_000
    assert info.subtype == "PCM_16"


def test_hrtf_config_rejects_excessive_memory_limit():
    with pytest.raises(SpatialAudioError, match="hard maximum"):
        HRTFConfig(max_hrir_memory_bytes=1024 * 1024 * 1024).validate()


def test_load_sofa_hrtf_rejects_delay_that_exceeds_hrir_limit(
    tmp_path, monkeypatch
):
    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    delays = np.full((4, 2), 20.0)
    _install_fake_sofa(monkeypatch, _fake_sofa_module(delays=delays))

    with pytest.raises(SpatialAudioError, match="Data_Delay"):
        load_sofa_hrtf(sofa_path, max_hrir_samples=40)



def test_process_hrtf_audio_bytes_generates_bounded_stereo_wav(tmp_path, monkeypatch):
    import io
    import soundfile as sf

    from el_ai.media.spatial_audio import process_hrtf_audio_bytes

    sofa_path = tmp_path / "test.sofa"
    sofa_path.write_bytes(b"SOFA")
    _install_fake_sofa(monkeypatch, _fake_sofa_module())

    audio = io.BytesIO()
    source = np.zeros(2048, dtype=np.float32)
    source[0] = 0.25
    sf.write(audio, source, 16_000, format="WAV", subtype="PCM_16")

    rendered = process_hrtf_audio_bytes(
        audio.getvalue(),
        sofa_path,
        HRTFConfig(
            rotation_seconds=4,
            block_size=256,
            max_duration_seconds=90,
            max_input_bytes=20_000_000,
            max_output_bytes=20_000_000,
        ),
    )
    info = sf.info(io.BytesIO(rendered))
    assert rendered.startswith(b"RIFF") and rendered[8:12] == b"WAVE"
    assert info.channels == 2
    assert info.samplerate == 16_000
    assert info.subtype == "PCM_16"



def test_load_sofa_hrtf_rejects_hrir_bank_memory_before_float_conversion(
    tmp_path, monkeypatch
):
    sofa_path = tmp_path / "large-bank.sofa"
    sofa_path.write_bytes(b"SOFA")
    fake = _fake_sofa_module()
    sofa = fake.read_sofa()
    sofa.Data_IR = np.zeros((4, 2, 32), dtype=np.float64)
    fake.read_sofa = lambda *_args, **_kwargs: sofa
    _install_fake_sofa(monkeypatch, fake)

    with pytest.raises(SpatialAudioError, match="memory limit"):
        load_sofa_hrtf(sofa_path, max_hrir_memory_bytes=1000)


def test_load_sofa_hrtf_rejects_excessive_measurement_shape_before_copy(
    tmp_path, monkeypatch
):
    sofa_path = tmp_path / "many-measurements.sofa"
    sofa_path.write_bytes(b"SOFA")
    fake = _fake_sofa_module()
    sofa = fake.read_sofa()
    sofa.Data_IR = np.zeros((5, 2, 32), dtype=np.float32)
    fake.read_sofa = lambda *_args, **_kwargs: sofa
    _install_fake_sofa(monkeypatch, fake)

    with pytest.raises(SpatialAudioError, match="dimensions"):
        load_sofa_hrtf(sofa_path, max_measurements=4)



def test_loads_real_sofar_simple_free_field_hrir_file(tmp_path):
    import sofar

    sofa_path = tmp_path / "roundtrip.sofa"
    measurements = 4
    sample_count = 64
    directions = np.asarray(
        [[0, 0, 1], [90, 0, 1], [180, 0, 1], [-90, 0, 1]],
        dtype=np.float64,
    )
    impulse_responses = np.zeros((measurements, 2, sample_count), dtype=np.float64)
    impulse_responses[:, 0, 0] = 1.0
    impulse_responses[:, 1, 0] = 0.75
    impulse_responses[:, 0, 1] = 0.1
    impulse_responses[:, 1, 1] = 0.08

    sofa = sofar.Sofa("SimpleFreeFieldHRIR")
    sofa.Data_IR = impulse_responses
    sofa.SourcePosition = directions
    sofa.Data_SamplingRate = 16_000
    sofa.Data_Delay = np.zeros((measurements, 2), dtype=np.float64)
    sofar.write_sofa(str(sofa_path), sofa)

    loaded = load_sofa_hrtf(sofa_path)

    assert loaded.impulse_responses.shape == (measurements, 2, sample_count)
    assert loaded.source_positions.shape == (measurements, 3)
    assert loaded.sampling_rate == 16_000
    assert np.allclose(loaded.impulse_responses[:, 0, 0], 1.0)
    assert np.allclose(loaded.impulse_responses[:, 1, 0], 0.75)
