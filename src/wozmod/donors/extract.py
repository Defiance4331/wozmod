"""Extract selected, verified donor members into a destination folder."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Callable, Iterable

from wozmod import native
from wozmod.discs.common import DiscError
from wozmod.discs.iso9660 import Iso9660
from wozmod.discs.xdvdfs import Xdvdfs
from wozmod.platform import staging_folder
from wozmod.workers import ordered_map

from .inventory import DONORS, Donor, DonorFile


def verify_file(path: Path | str, identity: DonorFile) -> Path:
    path = Path(path)
    if path.stat().st_size != identity.size:
        raise DiscError(f"Wrong donor member size: {identity.path}")
    if native.sha256_file(path) != identity.sha256:
        raise DiscError(f"Wrong donor member hash: {identity.path}")
    return path


def _open_disc(image: Path | str, donor: Donor):
    return (Iso9660 if donor.format == "iso9660" else Xdvdfs)(image)


def check_donor_image(image: Path | str, donor: Donor | str) -> None:
    """Raise DiscError (or OSError) unless the image lists every donor member at its pinned size.

    A listing check, not a hash check: extract_donor hashes the members it reads.
    """
    if isinstance(donor, str):
        donor = DONORS[donor]
    with _open_disc(image, donor) as disc:
        available = {member.path.casefold(): member.size for member in disc.files()}
    for member in donor.files:
        if not _holds(available.get(member.source.casefold()), member):
            raise DiscError(f"Missing or wrong-sized donor member: {member.source}")


def _holds(size: int | None, member: DonorFile) -> bool:
    """Whether a disc file of size bytes is the member's file: its size, or long enough to hold its slice."""
    if member.offset is None:
        return size == member.size
    return size is not None and member.offset + member.size <= size


def read_disc_member(image: Path | str, donor: Donor | str, path: str) -> bytes | None:
    """The bytes of one file in the image, or None when the image does not hold it."""
    if isinstance(donor, str):
        donor = DONORS[donor]
    with _open_disc(image, donor) as disc:
        try:
            with disc.open(path) as stream:
                return stream.read()
        except FileNotFoundError:
            return None


def _copy(source, output, member: DonorFile, on_chunk: Callable[[bytes], object] | None = None):
    """Copy the member's bytes, the whole file or its slice, yielding each count written."""
    if member.offset is None:
        yield from source.copy_into(output, on_chunk)
        return
    source.seek(member.offset)
    left = member.size
    while left:
        chunk = source.read(min(left, 1 << 20))
        if not chunk:
            raise DiscError(f"Short donor member: {member.source}")
        output.write(chunk)
        if on_chunk is not None:
            on_chunk(chunk)
        left -= len(chunk)
        yield len(chunk)


def _target(destination: Path, name: str) -> Path:
    target = destination / name
    if not target.parent.resolve().is_relative_to(destination.resolve()):
        raise ValueError("Destination member escapes through a symlink")
    return target


def extract_donor(
    image: Path | str,
    donor: Donor | str,
    destination: Path | str,
    *,
    files: Iterable[str] | None = None,
    on_bytes: Callable[[int, int], None] | None = None,
) -> tuple[Path, ...]:
    """Publish selected members only after every size and hash matches.

    on_bytes(done, total) is called as the members are read (it may raise to stop).
    """
    if isinstance(donor, str):
        donor = DONORS[donor]
    by_path = {member.path: member for member in donor.files}
    selected = tuple(by_path.values()) if files is None else tuple(
        by_path[name] for name in dict.fromkeys(files)
    )
    if not selected:
        return ()
    destination = Path(destination)
    targets = tuple(_target(destination, member.path) for member in selected)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = staging_folder(destination.parent, ".donor-")
    try:
        with _open_disc(image, donor) as disc:
            available = {member.path.casefold(): member for member in disc.files()}
            resolved = {}
            for member in selected:
                actual = available.get(member.source.casefold())
                if not _holds(actual and actual.size, member):
                    raise DiscError(f"Missing or wrong-sized donor member: {member.source}")
                resolved[member.source] = actual.path
            total, done = sum(member.size for member in selected), 0
            staged = {}
            unverified: list[DonorFile] = []
            for member in selected:
                path = Path(staging) / member.path
                path.parent.mkdir(parents=True, exist_ok=True)
                staged[member.path] = path
                hasher = native.module.Sha256() if native.module is not None else hashlib.sha256()
                hashed = 0

                def feed(chunk: bytes) -> None:
                    nonlocal hashed
                    hasher.update(chunk)
                    hashed += len(chunk)

                copied = 0
                with path.open("wb") as output, disc.open(resolved[member.source]) as source:
                    for count in _copy(source, output, member, feed):
                        copied += count
                        done += count
                        if on_bytes:
                            on_bytes(done, total)
                if copied != member.size:
                    raise DiscError(f"Wrong donor member size: {member.path}")
                if hashed == member.size:
                    if hasher.hexdigest() != member.sha256:
                        raise DiscError(f"Wrong donor member hash: {member.path}")
                else:
                    unverified.append(member)
            if len(unverified) > 1:
                workers = min(len(unverified), os.process_cpu_count() or 1, 8)
                for _ in ordered_map(lambda m: verify_file(staged[m.path], m), unverified, workers):
                    pass
            elif unverified:
                verify_file(staged[unverified[0].path], unverified[0])
            for member, target in zip(selected, targets, strict=True):
                _target(destination, member.path)
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged[member.path], target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return targets
