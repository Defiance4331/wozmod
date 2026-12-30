import hashlib
import os

import pytest

from synthetic import iso9660_image, xdvdfs_image
from wozmod.discs import DiscError
from wozmod.donors import Donor, DonorFile, check_donor_image, extract_donor


def _disc(tmp_path, content=b"authored"):
    return xdvdfs_image(tmp_path / "image", b"item", content)


def _donor(path="nested/result", content=b"authored"):
    return Donor("synthetic", "xdvdfs", (
        DonorFile(path, "item", len(content), hashlib.sha256(content).hexdigest()),
    ))


def _iso(tmp_path):
    return iso9660_image(tmp_path / "image", b"ITEM;1", b"authored")


def test_source_member_is_written_to_its_manifest_destination(tmp_path):
    destination = tmp_path / "output"
    outputs = extract_donor(_disc(tmp_path), _donor(), destination)
    assert outputs == (destination / "nested/result",)
    assert {p.relative_to(destination).as_posix(): p.read_bytes()
            for p in destination.rglob("*") if p.is_file()} == {"nested/result": b"authored"}


def test_two_slices_of_one_disc_file_are_written_from_their_offsets(tmp_path):
    """Bug: a slice is copied from the file's start, or the whole-file size check refuses a slice of a longer file."""
    image = _disc(tmp_path, b"0123456789")
    slices = {"first.bin": (1, b"12"), "second.bin": (6, b"678")}
    donor = Donor("synthetic", "xdvdfs", tuple(
        DonorFile(name, "item", len(data), hashlib.sha256(data).hexdigest(), offset)
        for name, (offset, data) in slices.items()))
    destination = tmp_path / "output"
    check_donor_image(image, donor)
    extract_donor(image, donor, destination)
    assert {p.name: p.read_bytes() for p in destination.iterdir()} == {"first.bin": b"12", "second.bin": b"678"}


def test_casefolded_iso_member_lookup_opens_the_actual_disc_spelling(tmp_path):
    donor = Donor("synthetic", "iso9660", _donor().files)
    outputs = extract_donor(_iso(tmp_path), donor, tmp_path / "output")
    assert [path.read_bytes() for path in outputs] == [b"authored"]


def test_same_size_wrong_hash_does_not_replace_an_existing_output(tmp_path):
    destination = tmp_path / "output"
    existing = destination / "nested/result"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"previous")
    with pytest.raises(DiscError, match="hash"):
        extract_donor(_disc(tmp_path, b"tampered"), _donor(), destination)
    assert existing.read_bytes() == b"previous"


@pytest.mark.parametrize("name", ["../outside", "/outside", "nested/../outside", "nested\\outside"])
def test_manifest_parent_component_cannot_write_outside_destination(name):
    with pytest.raises(ValueError, match="relative"):
        _donor(name)


def test_output_parent_symlink_cannot_redirect_an_extracted_member(tmp_path):
    destination = tmp_path / "output"
    destination.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (destination / "nested").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        extract_donor(_disc(tmp_path), _donor(), destination)
    assert list(outside.iterdir()) == []


def test_members_are_built_in_a_folder_with_the_destinations_permissions(tmp_path):
    """Bug: the members are built in a private temporary folder (tempfile), and on Windows the files moved out of it
    keep its owner-only access list, so the game fails to start (0xc0000022) for every other account. On Linux the
    same mistake shows as the folder's mode, which is what this reads while the member is copied."""
    destination, seen = tmp_path / "output" / "movie", []
    mask = os.umask(0o022)
    try:
        (tmp_path / "output" / "plain").mkdir(parents=True)
        extract_donor(_disc(tmp_path), _donor(), destination, on_bytes=lambda done, total: seen.extend(
            p.stat().st_mode for p in (tmp_path / "output").glob(".donor-*")))
    finally:
        os.umask(mask)
    assert seen and set(seen) == {(tmp_path / "output" / "plain").stat().st_mode}


def test_streamed_hash_verifies_without_reread_on_fallback_and_parallel_verifies_otherwise(tmp_path, monkeypatch):
    """Bug: falling back from copy_file_range skips hashing or re-reads every staged byte from disk, or parallel
    verification of copy_file_range members misses a hash mismatch."""
    import errno
    import struct
    from wozmod.donors import extract as extract_mod

    sector = 2048
    first, second = b"authored-alpha-1", b"authored-bravo-2"
    image = bytearray(36 * sector)
    descriptor = memoryview(image)[32 * sector:33 * sector]
    descriptor[:20] = descriptor[-20:] = b"MICROSOFT*XBOX*MEDIA"
    struct.pack_into("<II", descriptor, 20, 33, sector)
    rec_a = struct.pack("<HHIIBB", 0, 5, 34, len(first), 0x20, 5) + b"a.bin"
    rec_b = struct.pack("<HHIIBB", 0, 0, 35, len(second), 0x20, 5) + b"b.bin"
    image[33 * sector:33 * sector + len(rec_a)] = rec_a
    image[33 * sector + 20:33 * sector + 20 + len(rec_b)] = rec_b
    image[34 * sector:34 * sector + len(first)] = first
    image[35 * sector:35 * sector + len(second)] = second
    disc_path = tmp_path / "two-file.iso"
    disc_path.write_bytes(image)

    donor = Donor("synthetic", "xdvdfs", (
        DonorFile("a.bin", "a.bin", len(first), hashlib.sha256(first).hexdigest()),
        DonorFile("b.bin", "b.bin", len(second), hashlib.sha256(second).hexdigest()),
    ))
    bad_donor = Donor("synthetic", "xdvdfs", (
        DonorFile("a.bin", "a.bin", len(first), hashlib.sha256(first).hexdigest()),
        DonorFile("b.bin", "b.bin", len(second), "0" * 64),
    ))

    with monkeypatch.context() as patch:
        def no_cfr(*args):
            raise OSError(errno.ENOSYS, "no copy_file_range")

        verify_calls = []
        patch.setattr(os, "copy_file_range", no_cfr, raising=False)
        patch.setattr(extract_mod, "verify_file", lambda *a: verify_calls.append(a))
        out = tmp_path / "fallback"
        extract_donor(disc_path, donor, out)
        assert verify_calls == []
        assert (out / "a.bin").read_bytes() == first and (out / "b.bin").read_bytes() == second
        with pytest.raises(DiscError, match="hash"):
            extract_donor(disc_path, bad_donor, tmp_path / "fallback-bad")

    out_par = tmp_path / "parallel"
    extract_donor(disc_path, donor, out_par)
    assert (out_par / "a.bin").read_bytes() == first and (out_par / "b.bin").read_bytes() == second
    with pytest.raises(DiscError, match="hash"):
        extract_donor(disc_path, bad_donor, tmp_path / "parallel-bad")
