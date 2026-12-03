"""Structured error types, safe I/O helpers, and strict JSON/path validation."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any


class InputError(Exception):
    """Invalid CLI arguments, unsafe path, unreadable input, or existing output (exit code 2)."""

    def __init__(self, code: str, message: str, location: str = ".") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.location = location


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path is a POSIX symlink or Windows reparse point/junction."""
    try:
        info = path.lstat()
    except OSError:
        return path.is_symlink()
    reparse = bool(
        os.name == "nt"
        and getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    return path.is_symlink() or stat.S_ISLNK(info.st_mode) or reparse


def no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """JSON object_pairs_hook that rejects duplicate keys at every nesting level."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_strict_json(raw: bytes, label: str = "json") -> Any:
    """Decode UTF-8 JSON without BOM and reject duplicate keys."""
    if raw.startswith(b"\xef\xbb\xbf"):
        raise InputError("E_JSON", f"JSON must be UTF-8 without BOM: {label}", label)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputError("E_JSON", f"Invalid UTF-8 in JSON ({label}): {exc}", label) from exc
    try:
        return json.loads(text, object_pairs_hook=no_duplicate_keys)
    except ValueError as exc:
        raise InputError("E_JSON", f"Invalid JSON ({label}): {exc}", label) from exc


def bounded_read_bytes(path: Path, limit: int, label: str) -> bytes:
    """Read at most `limit` bytes from a regular, non-symlink file."""
    try:
        if is_reparse_or_symlink(path):
            raise InputError("E_UNSAFE_PATH", f"Refusing symlink/reparse file: {label}", label)
        if not path.exists():
            raise InputError("E_INPUT_INVALID", f"File does not exist: {label}", label)
        if not path.is_file():
            raise InputError("E_INPUT_INVALID", f"Expected regular file: {label}", label)
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except InputError:
        raise
    except OSError as exc:
        raise InputError("E_READ_ERROR", f"Cannot read {label}: {exc}", label) from exc
    if len(data) > limit:
        raise InputError("E_IO", f"File exceeds {limit} bytes limit: {label}", label)
    return data


def sha256_bytes(data: bytes) -> str:
    """Return lowercase hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()
