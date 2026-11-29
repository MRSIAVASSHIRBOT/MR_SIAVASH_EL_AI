import io
import stat
import zipfile
from pathlib import Path

import pytest

from el_ai.telegram.archive_tools import (
    ArchiveLimits,
    ArchiveToolError,
    create_zip,
    extract_zip,
    inspect_zip,
)


def _zip_with_member(name: str, content: bytes = b"test") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


def test_create_inspect_and_extract_round_trip(tmp_path: Path):
    original = {
        "notes/readme.txt": "سلام".encode("utf-8"),
        "data/value.bin": bytes(range(64)),
    }
    payload = create_zip(original)
    entries = inspect_zip(payload)
    assert {entry.path for entry in entries} == set(original)
    assert all(not entry.is_directory for entry in entries)

    extracted = extract_zip(payload, tmp_path / "out")
    assert {entry.path for entry in extracted} == set(original)
    for name, content in original.items():
        assert (tmp_path / "out" / name).read_bytes() == content
        assert (tmp_path / "out" / name).stat().st_mode & 0o777 == 0o600


def test_create_zip_stores_highly_compressible_content_to_avoid_zip_bomb_ratio(tmp_path: Path):
    content = b"\x00" * 500_000
    payload = create_zip({"zeros.bin": content})
    entries = inspect_zip(payload)
    assert entries[0].uncompressed_bytes == len(content)
    assert entries[0].compressed_bytes == len(content)
    assert extract_zip(payload, tmp_path / "out")[0].path == "zeros.bin"


@pytest.mark.parametrize(
    "name",
    [
        "../escape.txt",
        "/absolute.txt",
        "folder/../../escape.txt",
        r"folder\escape.txt",
        "C:/windows.txt",
        "folder//empty.txt",
        "folder/./dot.txt",
        "folder/CON.txt",
        "folder/name?.txt",
        "folder/trailing. ",
    ],
)
def test_unsafe_member_names_are_rejected_on_creation(name: str):
    with pytest.raises(ArchiveToolError):
        create_zip({name: b"x"})


@pytest.mark.parametrize(
    "name",
    [
        "../escape.txt",
        "/absolute.txt",
        r"folder\escape.txt",
        "C:/windows.txt",
        "folder/CON.txt",
        "folder/name?.txt",
    ],
)
def test_unsafe_member_names_are_rejected_on_inspection(name: str):
    with pytest.raises(ArchiveToolError):
        inspect_zip(_zip_with_member(name))


def test_duplicate_and_casefold_colliding_names_are_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("Readme.txt", b"a")
        archive.writestr("README.TXT", b"b")
    with pytest.raises(ArchiveToolError, match="duplicate or colliding"):
        inspect_zip(buffer.getvalue())


def test_file_directory_path_collisions_are_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("a", b"file")
        archive.writestr("a/b.txt", b"child")
    with pytest.raises(ArchiveToolError, match="used as a directory"):
        inspect_zip(buffer.getvalue())


def test_symlink_entries_are_rejected():
    buffer = io.BytesIO()
    info = zipfile.ZipInfo("link")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(info, "target")
    with pytest.raises(ArchiveToolError, match="Symbolic links"):
        inspect_zip(buffer.getvalue())


def test_encrypted_and_unsupported_compression_methods_are_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("plain.txt", b"safe")
    payload = bytearray(buffer.getvalue())
    # Set the encryption bit in the local header and central directory.
    local_flags_offset = 6
    central_offset = payload.find(b"PK\x01\x02")
    payload[local_flags_offset] |= 0x01
    payload[central_offset + 8] |= 0x01
    with pytest.raises(ArchiveToolError, match="Encrypted"):
        inspect_zip(bytes(payload))


def test_per_file_total_file_count_and_archive_size_limits():
    limits = ArchiveLimits(
        max_archive_bytes=400,
        max_entries=2,
        max_total_uncompressed_bytes=15,
        max_file_bytes=8,
        max_compression_ratio=20,
    )
    with pytest.raises(ArchiveToolError, match="per-file"):
        create_zip({"large.txt": b"x" * 9}, limits=limits)
    with pytest.raises(ArchiveToolError, match="total ZIP"):
        create_zip({"a.txt": b"12345678", "b.txt": b"abcdefgh"}, limits=limits)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("a", b"a")
        archive.writestr("b", b"b")
        archive.writestr("c", b"c")
    with pytest.raises(ArchiveToolError, match="number of entries"):
        inspect_zip(buffer.getvalue(), limits=limits)
    with pytest.raises(ArchiveToolError, match="archive size"):
        inspect_zip(b"Z" * 401, limits=limits)


def test_high_compression_ratio_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("zeros.bin", b"\x00" * 100_000)
    with pytest.raises(ArchiveToolError, match="compression-ratio"):
        inspect_zip(buffer.getvalue())


def test_existing_files_are_never_overwritten(tmp_path: Path):
    destination = tmp_path / "out"
    destination.mkdir()
    (destination / "hello.txt").write_text("keep", encoding="utf-8")
    payload = create_zip({"hello.txt": b"replace"})
    with pytest.raises(ArchiveToolError, match="never overwrites"):
        extract_zip(payload, destination)
    assert (destination / "hello.txt").read_text(encoding="utf-8") == "keep"


def test_symlink_extraction_root_is_rejected(tmp_path: Path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is not available")
    with pytest.raises(ArchiveToolError, match="symbolic link"):
        extract_zip(create_zip({"x.txt": b"x"}), link)


def test_malformed_zip_is_rejected():
    with pytest.raises(ArchiveToolError):
        inspect_zip(b"not-a-zip")


def test_invalid_limits_are_rejected():
    with pytest.raises(ValueError):
        ArchiveLimits(max_entries=0)
    with pytest.raises(ValueError):
        ArchiveLimits(max_file_bytes=True)


def test_symlinked_parent_inside_extraction_root_is_rejected(tmp_path: Path):
    root = tmp_path / "out"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is not available")
    payload = create_zip({"linked/escape.txt": b"do not write"})
    with pytest.raises(ArchiveToolError, match="symbolic-link directories"):
        extract_zip(payload, root)
    assert not (outside / "escape.txt").exists()


def test_corrupt_member_crc_removes_partial_output(tmp_path: Path):
    payload = bytearray(create_zip({"hello.txt": b"hello world"}))
    central = payload.find(b"PK\\x01\\x02")
    if central < 0:
        pytest.skip("ZIP central directory is unavailable")
    # Corrupt the CRC field in the central-directory record.
    payload[central + 16] ^= 0xFF
    destination = tmp_path / "out"
    with pytest.raises(ArchiveToolError):
        extract_zip(bytes(payload), destination)
    assert not (destination / "hello.txt").exists()
