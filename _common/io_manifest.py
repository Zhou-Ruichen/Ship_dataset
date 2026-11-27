"""Input digests and atomic product manifest output."""

import hashlib
import json
import subprocess
from collections.abc import Iterable
from pathlib import Path

from .file_io import atomic_write_text


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_files(paths: Iterable[Path]) -> dict[str, str]:
    return {str(path): sha256_file(path) for path in sorted({path.resolve() for path in paths})}


def git_revision(checkout: Path) -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()


def _worktrees(checkout: Path) -> list[Path]:
    listing = subprocess.check_output(["git", "worktree", "list", "--porcelain", "-z"], cwd=checkout, text=True)
    return [Path(entry.removeprefix("worktree ")).resolve()
            for entry in listing.split("\0") if entry.startswith("worktree ")]


def primary_checkout(checkout: Path) -> Path:
    return _worktrees(checkout)[0]


def require_durable_paths(checkout: Path, paths: Iterable[Path]) -> None:
    linked = _worktrees(checkout)[1:]
    for path in paths:
        resolved = path.resolve()
        if any(resolved.is_relative_to(worktree) for worktree in linked):
            raise ValueError(f"Archive this product under the primary checkout or a durable data root first: {resolved}")


def write_product_manifest(path: Path, fields: dict, *, ensure_ascii: bool = True) -> None:
    atomic_write_text(json.dumps(fields, indent=2, ensure_ascii=ensure_ascii) + "\n", path)
