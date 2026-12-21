"""Descriptor-based I/O for canonical paths approved by the MCP allowlist."""

from __future__ import annotations

import os
import secrets
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    """Open each component relative to its pinned parent, without following links."""
    if not (
        os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
    ):
        raise ValueError("Secure MCP workspace access requires directory descriptor support.")
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Secure MCP workspace access requires a canonical path.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for name in path.parts[1:]:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def open_regular(path: Path) -> Iterator[BinaryIO]:
    """Open an approved file and check the type of the exact object being read."""
    with _directory(path.parent) as parent:
        # Avoid blocking on a FIFO even if the entry changes after validation.
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError(f"MCP path is not a regular file: {path}")
            yield handle


@contextmanager
def parser_input(path: Path) -> Iterator[Path]:
    """Adapt a checked file to existing path-only parsers, preserving its format and name."""
    with open_regular(path) as source, TemporaryDirectory(prefix="dataforge-mcp-") as private:
        copy = Path(private) / path.name
        with copy.open("wb") as target:
            shutil.copyfileobj(source, target)
        yield copy


@contextmanager
def _staging_child(parent: int, name: str) -> Iterator[int]:
    with suppress(FileExistsError):
        os.mkdir(name, mode=0o700, dir_fd=parent)
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def write_profile(parent: Path, name: str, payload: bytes) -> Path:
    """Publish a private profile artifact atomically in the pinned staging directory."""
    with (
        _directory(parent) as workspace,
        _staging_child(workspace, ".dataforge") as metadata,
        _staging_child(metadata, "staging") as stage,
    ):
        directory = os.fstat(stage)
        if directory.st_uid != os.geteuid() or directory.st_mode & 0o022:
            raise ValueError("MCP staging must be writable only by the server user.")
        try:
            existing = os.stat(name, dir_fd=stage, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing.st_mode):
                raise ValueError("Refusing redirected or non-regular staging file.")

        temporary = f".profile-{secrets.token_hex(16)}.tmp"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=stage)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, name, src_dir_fd=stage, dst_dir_fd=stage)
            os.fsync(stage)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=stage)
    return parent / ".dataforge" / "staging" / name
