# EL Spatial Audio Engine

The first EL_AI spatial-audio module is an offline, bounded audio processor. It turns a mono or stereo source into a moving stereo WAV using time-varying equal-power panning of the stereo mid signal, retained side-channel information, interaural level differences (ILD), a small interaural time difference (ITD), and restrained cross-channel reflections. The local Telegram polling runtime can process an audio/voice upload automatically, or a supported audio document with the `/spatial` caption command.

## Important acoustic limitation

This first version is a **binaural-cue effect**, not a full HRTF renderer. It does not use measured head-related impulse responses (HRIR/HRTF), individualized ear geometry, or a head-tracking sensor. In particular, front/back and elevation localization are not guaranteed. The "8D" label is a popular name for a production effect, not eight physical dimensions.

## Install

```bash
python -m pip install -e ".[audio]"
```

The audio extra installs NumPy and SoundFile. Actual input formats depend on the libsndfile build installed with SoundFile; Ogg/Opus voice decoding is available only when that build includes Opus support. The output is always stereo WAV, PCM 16-bit.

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
- Telegram audio captions accept `/spatial [rotation_seconds] [wet]`, for example `/spatial 6 0.18`.
- File-path CLI input is limited to 100 MiB, mono/stereo, 8–48 kHz and at most 180 seconds. Telegram audio is stricter: 20 MB input, mono/stereo, 8–48 kHz, at most 90 seconds, and 20 MB WAV output. The processor estimates the PCM-16 stereo output size from decoder metadata before allocating the decoded sample array.
- Input and output paths must differ. The core processor does not upload audio or contact a remote service. When invoked through Telegram, EL_AI downloads the user-submitted file from Telegram and sends the generated WAV back to the same authorized private chat. Audio/voice message fields are processed automatically; generic document uploads require the `/spatial` caption. The initial Telegram integration is available only in the local polling runtime, not the Cloudflare bridge worker.

## Integration status

This is a reusable local processing core. Telegram local-polling intake, private-chat authorization, bounded download and idempotent document delivery are now connected. Cloudflare bridge audio processing is not included in this release.
