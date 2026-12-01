"""Media processing capabilities for EL_AI."""

from el_ai.media.spatial_audio import (
    SpatialAudioConfig,
    SpatialAudioError,
    HRTFConfig,
    load_sofa_hrtf,
    process_hrtf_audio_file,
    render_hrtf_spatial_audio,
    process_audio_file,
    process_spatial_audio_bytes,
    render_spatial_audio,
)

__all__ = [
    "SpatialAudioConfig",
    "SpatialAudioError",
    "HRTFConfig",
    "load_sofa_hrtf",
    "process_hrtf_audio_file",
    "render_hrtf_spatial_audio",
    "process_audio_file",
    "process_spatial_audio_bytes",
    "render_spatial_audio",
]
