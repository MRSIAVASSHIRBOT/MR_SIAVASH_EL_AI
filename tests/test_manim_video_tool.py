from __future__ import annotations

import importlib
import sys
import tomllib
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

render_module = importlib.import_module("tools.manim_video.render")
PINNED_MANIM_VERSION = render_module.PINNED_MANIM_VERSION
QUALITY_PRESETS = render_module.QUALITY_PRESETS
SCENE_REGISTRY = render_module.SCENE_REGISTRY
build_command = render_module.build_command
resolve_scene = render_module.resolve_scene


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def test_manim_is_an_exact_optional_dependency() -> None:
    project = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    optional = project["project"]["optional-dependencies"]

    assert optional["video-manim"] == [f"manim=={PINNED_MANIM_VERSION}"]
    assert "video-manim" not in project["project"]["dependencies"]


def test_renderer_registry_contains_only_repository_owned_scene() -> None:
    assert set(SCENE_REGISTRY) == {"deployment_pipeline"}

    scene_path, class_name = resolve_scene("deployment_pipeline")
    assert scene_path.is_file()
    assert scene_path.parent == (REPOSITORY_ROOT / "tools/manim_video/scenes").resolve()
    assert class_name == "DeploymentPipelineScene"


def test_scene_registry_rejects_unknown_or_path_like_names() -> None:
    with pytest.raises(ValueError, match="Unknown scene"):
        resolve_scene("../README")

    with pytest.raises(ValueError, match="Unknown scene"):
        resolve_scene("user_supplied.py")


def test_quality_presets_are_portrait_and_bounded() -> None:
    for preset in QUALITY_PRESETS.values():
        assert preset.width > 0
        assert preset.height > preset.width
        assert preset.fps in {24, 30}
        assert preset.width * preset.height <= 1_000_000


def test_command_uses_fixed_scene_and_never_invokes_a_shell(tmp_path: Path) -> None:
    command = build_command(
        "deployment_pipeline",
        "preview",
        tmp_path / "media",
        python_executable="python-test",
    )

    assert command[:3] == ["python-test", "-m", "manim"]
    assert "--format" in command
    assert command[command.index("--format") + 1] == "mp4"
    assert command[command.index("--resolution") + 1] == "540,960"
    assert command[command.index("--fps") + 1] == "24"
    assert command[-1] == "DeploymentPipelineScene"
    assert command[-2].endswith("deployment_pipeline.py")
    assert all("\n" not in part and "\x00" not in part for part in command)


def test_renderer_scene_text_is_explicit_and_persian_first() -> None:
    scene = (
        REPOSITORY_ROOT / "tools/manim_video/scenes/deployment_pipeline.py"
    ).read_text(encoding="utf-8")

    assert "نوشتن کد" in scene
    assert "ادغام تغییرات" in scene
    assert "PRODUCTION" in scene
    assert "پایش نسخهٔ زنده" in scene
    assert "set_points_as_corners" in scene
