"""Bounded streams for files whose bytes occupy disc extents."""

from __future__ import annotations

import bisect
import errno
import io
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator


class DiscError(ValueError):
    """A disc or archive does not satisfy its format."""


@dataclass(frozen=True)
class DiscFile:
    path: str
    size: int


class _DiscReader:
    """Shared file handle, bounds-checked read, and filename guard for disc image readers."""

    _FORMAT = "disc"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._source = self.path.open("rb")
        self._size = os.fstat(self._source.fileno()).st_size

    def __enter__(self):
        self._check_open()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._source.close()

    def _check_open(self) -> None:
        if self._source.closed:
            raise ValueError(f"{self._FORMAT} reader is closed")

    def _read_at(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self._size:
            raise DiscError(f"{self._FORMAT} read extends beyond the image")
        self._source.seek(offset)
        result = self._source.read(size)
        if len(result) != size:
            raise DiscError(f"Truncated {self._FORMAT} image")
        return result

    @classmethod
    def _validate_name(cls, name: str) -> str:
        if not name or name in (".", "..") or any(c in name for c in "/\\\x00"):
            raise DiscError(f"Unsafe {cls._FORMAT} filename")
        return name


class ExtentStream(io.RawIOBase):
    """A seekable, read-only view over ordered byte extents."""

    def __init__(self, path: Path, extents: tuple[tuple[int, int], ...]):
        super().__init__()
        self._source = Path(path).open("rb")
        source_size = os.fstat(self._source.fileno()).st_size
        self._extents = tuple(extents)
        self._ends: list[int] = []
        total = 0
        for offset, size in self._extents:
            if offset < 0 or size < 0 or offset + size > source_size:
                self._source.close()
                raise DiscError("File extent is outside the image")
            total += size
            self._ends.append(total)
        self._size = total
        self._position = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        self._checkClosed()
        return self._position

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        self._checkClosed()
        if whence == os.SEEK_SET:
            position = offset
        elif whence == os.SEEK_CUR:
            position = self._position + offset
        elif whence == os.SEEK_END:
            position = self._size + offset
        else:
            raise ValueError("Invalid seek origin")
        if position < 0:
            raise ValueError("Negative seek position")
        self._position = position
        return position

    def readinto(self, buffer) -> int:
        self._checkClosed()
        view = memoryview(buffer).cast("B")
        remaining = min(len(view), max(0, self._size - self._position))
        written = 0
        while remaining:
            index = bisect.bisect_right(self._ends, self._position)
            start = self._ends[index - 1] if index else 0
            offset, size = self._extents[index]
            relative = self._position - start
            count = min(remaining, size - relative)
            self._source.seek(offset + relative)
            actual = self._source.readinto(view[written:written + count])
            if actual != count:
                raise DiscError("Truncated file extent")
            written += count
            remaining -= count
            self._position += count
        return written

    def copy_into(self, target: BinaryIO, on_chunk: Callable[[bytes], object] | None = None) -> Iterator[int]:
        """Copy the whole file to the end of `target`, yielding each count copied. The kernel copies it where it can,
        sharing the image's blocks where the filesystem allows (btrfs and XFS do for block-aligned ranges); reads and
        writes take over elsewhere (another filesystem, Windows), feeding each chunk to `on_chunk` when given."""
        self._checkClosed()
        target.flush()
        copied = 0
        for offset, size in self._extents:
            while size:
                try:
                    count = os.copy_file_range(self._source.fileno(), target.fileno(), min(size, 1 << 30), offset)
                except (AttributeError, OSError) as error:
                    if copied or isinstance(error, OSError) and error.errno not in (
                            errno.EXDEV, errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
                        raise
                    self.seek(0)
                    while chunk := self.read(1 << 20):
                        target.write(chunk)
                        if on_chunk is not None:
                            on_chunk(chunk)
                        yield len(chunk)
                    return
                if not count:
                    raise DiscError("Truncated file extent")
                offset, size, copied = offset + count, size - count, copied + count
                yield count

    def close(self) -> None:
        if not self.closed:
            self._source.close()
        super().close()
