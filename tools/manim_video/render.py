"""Render reviewed, repository-owned Manim scenes to bounded MP4 files.

This tool is intentionally separate from Telegram and Cloudflare Worker startup.
Only scene identifiers in SCENE_REGISTRY can be selected; arbitrary Python
scene paths and shell commands are never accepted.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Sequence

PINNED_MANIM_VERSION = "0.22.1"
MAX_RENDER_SECONDS = 900
MAX_VIDEO_SECONDS = 45.0
MAX_OUTPUT_BYTES = 120 * 1024 * 1024

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
TOOL_ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class QualityPreset:
    width: int
    height: int
    fps: int


QUALITY_PRESETS: dict[str, QualityPreset] = {
    "preview": QualityPreset(width=540, height=960, fps=24),
    "standard": QualityPreset(width=720, height=1280, fps=30),
}

# The renderer accepts stable identifiers, never caller-provided Python paths.
SCENE_REGISTRY: dict[str, tuple[str, str]] = {
    "deployment_pipeline": (
        "scenes/deployment_pipeline.py",
        "DeploymentPipelineScene",
    ),
}


def resolve_scene(scene_id: str) -> tuple[Path, str]:
    """Resolve one scene from the closed local registry."""
    definition = SCENE_REGISTRY.get(scene_id)
    if definition is None:
        allowed = ", ".join(sorted(SCENE_REGISTRY))
        raise ValueError(f"Unknown scene '{scene_id}'. Allowed scenes: {allowed}")

    relative_path, class_name = definition
    scene_path = (TOOL_ROOT / relative_path).resolve()
    if not scene_path.is_relative_to(TOOL_ROOT.resolve()):
        raise ValueError("Registered scene path escapes the Manim tool directory.")
    if not scene_path.is_file() or scene_path.suffix != ".py":
        raise FileNotFoundError(f"Registered scene is missing: {relative_path}")
    if not class_name.isidentifier():
        raise ValueError("Registered scene class name is invalid.")
    return scene_path, class_name


def build_command(
    scene_id: str,
    quality: str,
    media_dir: Path,
    *,
    python_executable: str = sys.executable,
) -> list[str]:
    """Build a shell-free Manim command for a registered scene."""
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"Unknown quality '{quality}'.")
    scene_path, class_name = resolve_scene(scene_id)
    preset = QUALITY_PRESETS[quality]
    return [
        python_executable,
        "-m",
        "manim",
        "--verbosity",
        "warning",
        "--format",
        "mp4",
        "--output_file",
        scene_id,
        "--media_dir",
        str(media_dir),
        "--resolution",
        f"{preset.width},{preset.height}",
        "--fps",
        str(preset.fps),
        str(scene_path),
        class_name,
    ]


def _check_installation() -> dict[str, str]:
    """Require the reviewed Manim pin and its PyAV video reader."""
    try:
        installed_version = version("manim")
    except PackageNotFoundError as exc:
        raise RuntimeError(
            'Manim is not installed. Run: python -m pip install -e ".[video-manim]"'
        ) from exc

    if installed_version != PINNED_MANIM_VERSION:
        raise RuntimeError(
            f"Unsupported Manim version {installed_version}; "
            f"this tool is reviewed for {PINNED_MANIM_VERSION}."
        )

    try:
        import av  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyAV is missing from the Manim installation; reinstall the video-manim extra."
        ) from exc

    return {"manim": installed_version, "pyav": getattr(av, "__version__", "unknown")}


def _inspect_mp4(path: Path) -> dict[str, object]:
    """Read media metadata with PyAV and reject unexpected output."""
    try:
        import av  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("PyAV is required to verify the rendered MP4.") from exc

    with av.open(str(path), mode="r") as container:
        streams = list(container.streams.video)
        if len(streams) != 1:
            raise RuntimeError("Rendered output must contain exactly one video stream.")

        stream = streams[0]
        if stream.width <= 0 or stream.height <= 0:
            raise RuntimeError("Rendered MP4 has invalid video dimensions.")

        if stream.duration is not None and stream.time_base is not None:
            duration = float(stream.duration * stream.time_base)
        elif container.duration is not None:
            duration = float(container.duration) / 1_000_000
        else:
            raise RuntimeError("Rendered MP4 does not report a verifiable duration.")

        if not 1.0 <= duration <= MAX_VIDEO_SECONDS:
            raise RuntimeError(
                f"Rendered duration {duration:.2f}s is outside the 1–{MAX_VIDEO_SECONDS:.0f}s limit."
            )

        codec = stream.codec_context.name or "unknown"
        fps = float(stream.average_rate) if stream.average_rate else 0.0
        return {
            "width": int(stream.width),
            "height": int(stream.height),
            "duration_seconds": round(duration, 3),
            "fps": round(fps, 3),
            "codec": codec,
        }


def render_scene(
    scene_id: str,
    output_path: str | Path,
    *,
    quality: str = "preview",
    overwrite: bool = False,
    timeout_seconds: int = 600,
) -> dict[str, object]:
    """Render a registry scene, validate its MP4, then atomically write the file."""
    if timeout_seconds < 1 or timeout_seconds > MAX_RENDER_SECONDS:
        raise ValueError(f"timeout_seconds must be between 1 and {MAX_RENDER_SECONDS}.")
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"Unknown quality '{quality}'.")

    _check_installation()
    output = Path(output_path).expanduser()
    if output.suffix.lower() != ".mp4":
        raise ValueError("Output filename must end with .mp4.")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    if output.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {output}. Pass --overwrite to replace it."
        )

    with tempfile.TemporaryDirectory(
        prefix="el-ai-manim-",
        dir=str(output.parent),
    ) as temporary_directory:
        workspace = Path(temporary_directory)
        media_dir = workspace / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        command = build_command(scene_id, quality, media_dir)

        try:
            completed = subprocess.run(
                command,
                cwd=REPOSITORY_ROOT,
                check=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Manim exceeded the {timeout_seconds}-second render timeout."
            ) from exc

        if completed.returncode != 0:
            details = (completed.stderr or completed.stdout or "No renderer output")[-4000:]
            raise RuntimeError(f"Manim render failed (exit {completed.returncode}):\n{details}")

        candidates = [
            candidate
            for candidate in media_dir.rglob(f"{scene_id}.mp4")
            if candidate.is_file()
        ]
        if len(candidates) != 1:
            raise RuntimeError(
                f"Expected exactly one rendered MP4, found {len(candidates)}."
            )

        rendered = candidates[0]
        size_bytes = rendered.stat().st_size
        if size_bytes <= 0 or size_bytes > MAX_OUTPUT_BYTES:
            raise RuntimeError(
                f"Rendered MP4 size {size_bytes} bytes is outside the allowed limit."
            )

        metadata = _inspect_mp4(rendered)
        preset = QUALITY_PRESETS[quality]
        if metadata["width"] != preset.width or metadata["height"] != preset.height:
            raise RuntimeError(
                "Rendered dimensions do not match the selected preset: "
                f"expected {preset.width}x{preset.height}, got "
                f"{metadata['width']}x{metadata['height']}."
            )

        partial = output.with_name(output.name + ".partial")
        try:
            shutil.copyfile(rendered, partial)
            os.replace(partial, output)
        finally:
            if partial.exists():
                partial.unlink()

    return {
        "scene": scene_id,
        "quality": quality,
        "output": str(output),
        "size_bytes": output.stat().st_size,
        **metadata,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render a reviewed EL_AI explainer-video scene with Manim."
    )
    parser.add_argument("--scene", choices=sorted(SCENE_REGISTRY))
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--quality",
        choices=sorted(QUALITY_PRESETS),
        default="preview",
    )
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=600)
    parser.add_argument("--list-scenes", action="store_true")
    parser.add_argument("--check", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.list_scenes:
            print(json.dumps(sorted(SCENE_REGISTRY), ensure_ascii=False))
            return 0
        if args.check:
            print(json.dumps(_check_installation(), ensure_ascii=False))
            return 0
        if not args.scene or not args.output:
            raise ValueError(
                "--scene and --output are required unless --check or --list-scenes is used."
            )

        result = render_scene(
            args.scene,
            args.output,
            quality=args.quality,
            overwrite=args.overwrite,
            timeout_seconds=args.timeout_seconds,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (FileNotFoundError, FileExistsError, RuntimeError, ValueError, OSError) as exc:
        print(f"manim-video: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
