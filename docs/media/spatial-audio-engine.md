# EL Spatial Audio Engine

EL_AI provides two offline spatial-audio renderers:

- **Cue-based stereo mode**: moving equal-power panning, interaural level/time cues and short cross-channel reflections. It does not claim measured HRTF localization.
- **Measured HRTF mode**: loads a caller-provided SOFA file using the standardized `SimpleFreeFieldHRIR` convention, interpolates nearby left/right HRIR measurements along a moving azimuth, and performs blockwise FFT convolution. The renderer preserves the stereo side signal at a conservative level.

## Acoustic and data requirements

SOFA is an open format for storing acoustical data such as HRIRs. The HRTF loader currently supports `SimpleFreeFieldHRIR` files with FIR data, spherical source positions in degrees, and two cartesian ear receivers. It expects positive-y to identify the left receiver and negative-y the right receiver in the SOFA coordinate frame.

The HRTF renderer uses inverse-distance interpolation of the three closest measured directions. The configured elevation is fixed while the azimuth rotates. It is measured-HRIR processing, not a head-tracked renderer; front/back and elevation perception still depend on the supplied dataset, headphones and listener.

No HRTF dataset is bundled or silently downloaded. HRTF datasets have their own licensing and attribution terms; use a SOFA file you are permitted to use. The software validates the SOFA metadata and size before processing.

## Install

Cue-based mode:

```bash
python -m pip install -e ".[audio]"
```

Measured HRTF mode:

```bash
python -m pip install -e ".[hrtf]"
```

The `hrtf` extra installs NumPy, SoundFile, SciPy and sofar. Input decoding depends on the libsndfile build installed with SoundFile; Ogg/Opus voice decoding is available only when that build includes Opus support.

## Python API: cue-based mode

```python
from el_ai.media.spatial_audio import SpatialAudioConfig, process_audio_file

result = process_audio_file(
    "input.wav",
    "output_spatial.wav",
    SpatialAudioConfig(rotation_seconds=8.0, wet=0.12),
)
print(result)
```

## Python API: measured HRTF mode

```python
from el_ai.media.spatial_audio import HRTFConfig, process_hrtf_audio_file

result = process_hrtf_audio_file(
    "input.wav",
    "output_hrtf.wav",
    "my-listener.sofa",
    HRTFConfig(
        rotation_seconds=8.0,
        start_azimuth_degrees=0.0,
        elevation_degrees=0.0,
        block_size=1024,
    ),
)
print(result)
```

## Command line

Cue-based stereo:

```bash
el-ai-spatial-audio input.mp3 output.wav --rotation 8 --wet 0.12
```

Measured HRTF from SOFA:

```bash
el-ai-spatial-audio input.wav output_hrtf.wav --sofa my-listener.sofa --rotation 8 --azimuth 0 --elevation 0
```

- `--rotation`: one complete azimuth orbit, 0.5–120 seconds.
- `--wet`: reflection amount for cue-based mode only, 0–0.35.
- `--sofa`: opt into measured HRIR mode using a local SOFA file.
- `--azimuth`: starting azimuth in degrees, -180 to 180.
- `--elevation`: fixed elevation in degrees, -90 to 90.
- HRTF processing resamples HRIRs to the source sample rate and retains the measured convolution tail in the WAV output.

## Cloudflare bridge audio/voice

When the bot runs through the Cloudflare Native webhook runtime, an owner-private Telegram audio or voice upload is stored as encrypted metadata in a short-lived D1 choice record. The Worker presents two inline buttons, 3D and 8D. The selection expires after 10 minutes and can be used once; only the configured owner in the same private chat can select it. Selecting a profile opens a Telegram Mini App on the owner's phone. The Worker verifies Telegram `initData` HMAC and owner identity before downloading the original Telegram file and returning it to that session. The Mini App decodes the source through the device's Web Audio API, applies the selected cue-based spatial preset, and uploads a bounded PCM-16 stereo WAV. The Worker validates that WAV and sends it to the same chat. Audio bytes never enter D1 and are not sent to an external audio-processing provider. The phone-side path needs no Windows PC, local Python consumer, Cloudflare Containers, or Workers Paid plan. Decoder availability depends on the Telegram WebView/browser and source codec.

## Resource limits

- Cue-based desktop input: 100 MiB, mono/stereo, 8–48 kHz, at most 180 seconds.
- HRTF desktop input: 100 MiB, mono/stereo, 8–48 kHz, at most 180 seconds.
- SOFA file: 256 MiB maximum by default, up to 100,000 measurements and 16,384 samples per HRIR, with a 512 MiB cap on raw and resampled HRIR banks; SOFA HRIR dimensions are checked before the float32 conversion copy.
- Output: stereo WAV/PCM-16, with a 200 MiB HRTF output ceiling.
- Telegram integration still uses the cue-based renderer in the local polling runtime: 20 MB input/output, 8–48 kHz and at most 90 seconds. HRTF SOFA selection is exposed in the local Python API and CLI, not as a user-supplied Telegram filesystem path.
- Audio is processed locally. The engine does not upload content to an external provider.

## Telegram

Send an audio or voice message in the owner-private chat. The bot asks you to choose 3D or 8D, then opens the phone-side workbench. Tap its start button to process and receive the WAV in the same chat. The current preset values are 3D (12-second rotation, wet reflection 0.08) and 8D (6-second rotation, wet reflection 0.22). These names are product presets for the cue-based renderer, not standardized audio formats. The Mini App accepts audio/voice messages; non-audio files continue through their existing processing path.

```text
/spatial 6 0.18
```

The first parameter is the orbit duration in seconds; the second is the reflection amount. Invalid or out-of-range values are rejected.

## Validation

Tests cover SOFA convention and metadata validation, receiver ordering, SOFA additional delays, HRTF resampling, measured-filter convolution, and existing Telegram cue-based processing.


## Owner-only Telegram HRTF mode

To enable measured HRTF processing in the local polling runtime:

1. Install the optional HRTF dependencies with `python -m pip install -e ".[hrtf]`.
2. Set `EL_AI_HRTF_SOFA_PATH` to an existing local `.sofa` file.
3. Configure `TELEGRAM_OWNER_IDS` with the owner's numeric Telegram ID.
4. Restart the local polling process.

Send an audio file as a Telegram audio/voice message or as a document with this caption:

```text
/spatial hrtf [rotation_seconds] [elevation_degrees]
```

For example: `/spatial hrtf 8 10`. This is owner-only and requires a private chat. The file path is loaded from local configuration; Telegram users cannot supply or override a filesystem path. The HRTF profile is rejected for Cloudflare bridge transport. When no SOFA path is configured, the existing cue-based renderer remains available.
