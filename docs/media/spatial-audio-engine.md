# EL Spatial Audio Engine

The first EL_AI spatial-audio module is an offline, bounded audio processor. It turns a mono or stereo source into a moving stereo WAV using time-varying equal-power panning, interaural level differences (ILD), a small interaural time difference (ITD), and restrained cross-channel reflections.

## Important acoustic limitation

This first version is a **binaural-cue effect**, not a full HRTF renderer. It does not use measured head-related impulse responses (HRIR/HRTF), individualized ear geometry, or a head-tracking sensor. In particular, front/back and elevation localization are not guaranteed. The "8D" label is a popular name for a production effect, not eight physical dimensions.

## Install

```bash
python -m pip install -e ".[audio]"
```

The audio extra installs NumPy and SoundFile. Actual input formats depend on the libsndfile build installed with SoundFile. The output is always stereo WAV, PCM 16-bit.

## Use from Python

```python
from el_ai.media.spatial_audio import SpatialAudioConfig, process_audio_file

result = process_audio_file(
    "input.wav",
    "output_spatial.wav",
    SpatialAudioConfig(rotation_seconds=8.0, wet=0.12),
)
print(result)
```

## Command line

```bash
el-ai-spatial-audio input.wav output_spatial.wav --rotation 8 --wet 0.12
```

- `--rotation`: duration of one full orbit, 0.5–120 seconds.
- `--wet`: reflection amount, 0–0.35.
- Input is limited to 100 MiB, mono/stereo, 8–96 kHz and 10 minutes by default.
- Input and output paths must differ. The processor does not upload audio or contact a remote service.

## Integration status

This is a reusable local processing core. It is not yet exposed as a Telegram command or Cloudflare endpoint. Telegram media intake, owner authorization, file delivery, job persistence and deployment need a separate bounded integration slice.
