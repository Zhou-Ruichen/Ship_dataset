"""Input digests and atomic product manifest output."""

import hashlib
import json
from pathlib import Path

from .file_io import atomic_write_text


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_product_manifest(path: Path, fields: dict, *, ensure_ascii: bool = True) -> None:
    atomic_write_text(json.dumps(fields, indent=2, ensure_ascii=ensure_ascii) + "\n", path)
