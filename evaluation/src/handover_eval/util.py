from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


class EvaluationError(RuntimeError):
    """An input or experiment violated an evaluation invariant."""


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_tree(path: Path) -> str:
    """Hash relative paths, file types, and contents for a reproducible directory identity."""
    root = path.resolve()
    digest = hashlib.sha256()
    for item in sorted(
        root.rglob("*"), key=lambda candidate: str(candidate.relative_to(root))
    ):
        relative = str(item.relative_to(root)).encode()
        digest.update(relative + b"\0")
        if item.is_symlink():
            digest.update(b"link\0" + os.readlink(item).encode() + b"\0")
        elif item.is_file():
            digest.update(b"file\0" + sha256_file(item).encode() + b"\0")
        elif item.is_dir():
            digest.update(b"dir\0")
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvaluationError(f"Cannot read JSON from {path}: {error}") from error


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def safe_relative(root: Path, value: str) -> Path:
    if not value or Path(value).is_absolute():
        raise EvaluationError(f"Artifact path must be relative: {value!r}")
    root = root.resolve()
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise EvaluationError(f"Artifact path escapes {root}: {value!r}") from error
    return candidate


def require_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvaluationError(f"{label} must be a non-empty string")
    return value
