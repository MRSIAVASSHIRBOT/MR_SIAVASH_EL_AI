"""Bounded ZIP creation and extraction with traversal and archive-bomb defenses."""

from __future__ import annotations

import os
import re
import stat
import unicodedata
import zlib
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Mapping

CHUNK_SIZE = 64 * 1024
_WINDOWS_RESERVED_NAMES = frozenset({"CON", "PRN", "AUX", "NUL"})


class ArchiveToolError(ValueError):
    """Raised when an archive or an extraction request violates safety limits."""


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    max_archive_bytes: int = 48_000_000
    max_entries: int = 100
    max_total_uncompressed_bytes: int = 48_000_000
    max_file_bytes: int = 16_000_000
    max_compression_ratio: int = 100

    def __post_init__(self) -> None:
        for field_name in (
            "max_archive_bytes",
            "max_entries",
            "max_total_uncompressed_bytes",
            "max_file_bytes",
            "max_compression_ratio",
        ):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{field_name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    path: str
    is_directory: bool
    uncompressed_bytes: int
    compressed_bytes: int


DEFAULT_ARCHIVE_LIMITS = ArchiveLimits()


def _canonical_member_name(name: str, *, is_directory: bool) -> str:
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 240
        or "\x00" in name
        or "\\" in name
        or name.startswith("/")
        or any(ord(character) < 0x20 or ord(character) == 0x7F for character in name)
    ):
        raise ArchiveToolError("Archive member path is invalid")

    normalized = unicodedata.normalize("NFC", name)
    if is_directory:
        if not normalized.endswith("/"):
            raise ArchiveToolError("Directory entry must end with a slash")
        normalized = normalized[:-1]
    elif normalized.endswith("/"):
        raise ArchiveToolError("File entry cannot end with a slash")

    parts = normalized.split("/")
    if not 1 <= len(parts) <= 16:
        raise ArchiveToolError("Archive member path has too many components")
    for component in parts:
        if (
            not component
            or component in {".", ".."}
            or component[-1] in {".", " "}
            or any(character in '<>:"|?*' for character in component)
            or len(component) > 100
        ):
            raise ArchiveToolError("Archive member contains an unsafe path component")
        stem = component.split(".", 1)[0].upper()
        if (
            stem in _WINDOWS_RESERVED_NAMES
            or re.fullmatch(r"(?:COM|LPT)[1-9]", stem) is not None
        ):
            raise ArchiveToolError("Archive member uses a reserved device name")
    return "/".join(parts)


def _register_member(
    path: str,
    *,
    is_directory: bool,
    seen: dict[str, str],
) -> None:
    key = path.casefold()
    if key in seen:
        raise ArchiveToolError("Archive contains duplicate or colliding paths")
    parts = key.split("/")
    for index in range(1, len(parts)):
        parent = "/".join(parts[:index])
        if seen.get(parent) == "file":
            raise ArchiveToolError("Archive file path is used as a directory")
    if not is_directory:
        prefix = key + "/"
        if any(existing.startswith(prefix) for existing in seen):
            raise ArchiveToolError("Archive directory path is used as a file")
    seen[key] = "directory" if is_directory else "file"


def _check_archive_size(payload: bytes, limits: ArchiveLimits) -> None:
    if not isinstance(payload, bytes):
        raise TypeError("ZIP archive payload must be bytes")
    if not payload or len(payload) > limits.max_archive_bytes:
        raise ArchiveToolError("ZIP archive is empty or exceeds the archive size limit")


def _validated_entries(
    archive: zipfile.ZipFile,
    limits: ArchiveLimits,
) -> tuple[tuple[zipfile.ZipInfo, ArchiveEntry], ...]:
    infos = archive.infolist()
    if not infos or len(infos) > limits.max_entries:
        raise ArchiveToolError("ZIP archive has an invalid number of entries")

    entries: list[tuple[zipfile.ZipInfo, ArchiveEntry]] = []
    seen: dict[str, str] = {}
    total_uncompressed = 0

    for info in infos:
        is_directory = info.is_dir()
        canonical_path = _canonical_member_name(info.filename, is_directory=is_directory)
        _register_member(canonical_path, is_directory=is_directory, seen=seen)

        if info.flag_bits & 0x1:
            raise ArchiveToolError("Encrypted ZIP entries are not supported")
        if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
            raise ArchiveToolError("ZIP compression method is not supported")
        if (
            isinstance(info.file_size, bool)
            or not isinstance(info.file_size, int)
            or info.file_size < 0
            or isinstance(info.compress_size, bool)
            or not isinstance(info.compress_size, int)
            or info.compress_size < 0
        ):
            raise ArchiveToolError("ZIP entry sizes are invalid")

        unix_mode = info.external_attr >> 16
        file_kind = stat.S_IFMT(unix_mode)
        if file_kind == stat.S_IFLNK:
            raise ArchiveToolError("Symbolic links are not allowed in ZIP archives")
        allowed_kinds = {0, stat.S_IFREG, stat.S_IFDIR}
        if file_kind not in allowed_kinds:
            raise ArchiveToolError("ZIP entry has an unsupported file type")
        if is_directory and file_kind == stat.S_IFREG:
            raise ArchiveToolError("ZIP directory entry has a regular-file mode")
        if not is_directory and file_kind == stat.S_IFDIR:
            raise ArchiveToolError("ZIP file entry has a directory mode")

        if is_directory:
            if info.file_size != 0 or info.compress_size != 0:
                raise ArchiveToolError("ZIP directory entry contains file data")
        else:
            if info.file_size > limits.max_file_bytes:
                raise ArchiveToolError("ZIP member exceeds the per-file extraction limit")
            total_uncompressed += info.file_size
            if total_uncompressed > limits.max_total_uncompressed_bytes:
                raise ArchiveToolError("ZIP archive exceeds the total extraction limit")
            if info.file_size:
                if info.compress_size == 0:
                    raise ArchiveToolError("ZIP entry has an invalid compression size")
                if info.file_size > info.compress_size * limits.max_compression_ratio:
                    raise ArchiveToolError("ZIP entry exceeds the compression-ratio limit")

        entries.append(
            (
                info,
                ArchiveEntry(
                    path=canonical_path,
                    is_directory=is_directory,
                    uncompressed_bytes=info.file_size,
                    compressed_bytes=info.compress_size,
                ),
            )
        )
    return tuple(entries)


def inspect_zip(
    payload: bytes,
    *,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
) -> tuple[ArchiveEntry, ...]:
    """Validate archive metadata without writing files or decompressing members."""
    _check_archive_size(payload, limits)
    try:
        with zipfile.ZipFile(BytesIO(payload), mode="r") as archive:
            entries = _validated_entries(archive, limits)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as exc:
        raise ArchiveToolError("ZIP archive is malformed or truncated") from exc
    return tuple(entry for _, entry in entries)


def create_zip(
    files: Mapping[str, bytes],
    *,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
) -> bytes:
    """Create a ZIP from validated in-memory files; no source filesystem access occurs."""
    if not isinstance(files, Mapping) or not files or len(files) > limits.max_entries:
        raise ArchiveToolError("ZIP creation requires a bounded, non-empty file mapping")

    validated: list[tuple[str, bytes]] = []
    seen: dict[str, str] = {}
    total_uncompressed = 0
    for raw_name, content in files.items():
        name = _canonical_member_name(raw_name, is_directory=False)
        _register_member(name, is_directory=False, seen=seen)
        if not isinstance(content, bytes):
            raise TypeError("ZIP file content must be bytes")
        if len(content) > limits.max_file_bytes:
            raise ArchiveToolError("Input file exceeds the per-file ZIP limit")
        total_uncompressed += len(content)
        if total_uncompressed > limits.max_total_uncompressed_bytes:
            raise ArchiveToolError("Input files exceed the total ZIP limit")
        validated.append((name, content))

    output = BytesIO()
    try:
        with zipfile.ZipFile(output, mode="w", allowZip64=False) as archive:
            for name, content in validated:
                info = zipfile.ZipInfo(filename=name)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o600) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                if content:
                    compressor = zlib.compressobj(level=6, wbits=-15)
                    compressed_length = len(compressor.compress(content) + compressor.flush())
                    if len(content) > compressed_length * limits.max_compression_ratio:
                        info.compress_type = zipfile.ZIP_STORED
                archive.writestr(info, content, compresslevel=6)
    except (OSError, zipfile.LargeZipFile, ValueError) as exc:
        raise ArchiveToolError("ZIP archive could not be created") from exc

    result = output.getvalue()
    if len(result) > limits.max_archive_bytes:
        raise ArchiveToolError("Created ZIP archive exceeds the output size limit")
    return result


def _ensure_safe_directory(root: Path, components: tuple[str, ...]) -> Path:
    """Create/check each directory component without following pre-existing symlinks."""
    current = root
    for component in components:
        current = current / component
        if current.is_symlink():
            raise ArchiveToolError("ZIP extraction refuses symbolic-link directories")
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            if current.is_symlink() or not current.is_dir():
                raise ArchiveToolError("ZIP directory conflicts with an existing path")
        except OSError as exc:
            raise ArchiveToolError("ZIP directory could not be created safely") from exc
        resolved = current.resolve(strict=True)
        if not resolved.is_relative_to(root):
            raise ArchiveToolError("ZIP directory resolves outside the extraction root")
    return current


def extract_zip(
    payload: bytes,
    destination: Path,
    *,
    limits: ArchiveLimits = DEFAULT_ARCHIVE_LIMITS,
) -> tuple[ArchiveEntry, ...]:
    """Extract to a dedicated directory without trusting names or archived permissions.

    Existing files are never overwritten. Files are created with O_EXCL and O_NOFOLLOW,
    written with bounded streaming reads, and removed if CRC or length validation fails.
    """
    _check_archive_size(payload, limits)
    root = Path(destination)
    if root.is_symlink():
        raise ArchiveToolError("Extraction destination cannot be a symbolic link")
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root_resolved = root.resolve(strict=True)
    except OSError as exc:
        raise ArchiveToolError("Extraction destination is unavailable") from exc
    if not root_resolved.is_dir():
        raise ArchiveToolError("Extraction destination must be a directory")

    extracted: list[ArchiveEntry] = []
    try:
        with zipfile.ZipFile(BytesIO(payload), mode="r") as archive:
            entries = _validated_entries(archive, limits)
            for info, entry in entries:
                target = root_resolved.joinpath(*PurePosixPath(entry.path).parts)
                relative_parts = PurePosixPath(entry.path).parts
                if entry.is_directory:
                    _ensure_safe_directory(root_resolved, relative_parts)
                    extracted.append(entry)
                    continue

                try:
                    _ensure_safe_directory(root_resolved, relative_parts[:-1])
                    if target.exists() or target.is_symlink():
                        raise ArchiveToolError("ZIP extraction never overwrites an existing path")
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                    descriptor = os.open(target, flags, 0o600)
                except ArchiveToolError:
                    raise
                except OSError as exc:
                    raise ArchiveToolError("ZIP destination path could not be created safely") from exc

                written = 0
                try:
                    with os.fdopen(descriptor, "wb") as output_file:
                        with archive.open(info, mode="r") as input_file:
                            while True:
                                chunk = input_file.read(CHUNK_SIZE)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if (
                                    written > limits.max_file_bytes
                                    or written > entry.uncompressed_bytes
                                ):
                                    raise ArchiveToolError("ZIP member expanded beyond its declared size")
                                output_file.write(chunk)
                        if written != entry.uncompressed_bytes:
                            raise ArchiveToolError("ZIP member size did not match its central-directory metadata")
                        output_file.flush()
                        os.fsync(output_file.fileno())
                except (OSError, RuntimeError, zipfile.BadZipFile, EOFError) as exc:
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise ArchiveToolError("ZIP member failed integrity or filesystem checks") from exc
                except ArchiveToolError:
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                extracted.append(entry)
    except ArchiveToolError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as exc:
        raise ArchiveToolError("ZIP archive is malformed or failed extraction") from exc

    return tuple(extracted)
