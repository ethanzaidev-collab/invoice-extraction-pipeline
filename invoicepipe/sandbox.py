"""Run the reader in a separate process with a time limit and an empty environment."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from invoicepipe.config import ROOT, Settings
from invoicepipe.reader import Unreadable
from invoicepipe.words import Document


def _run(source: Path, folder: str, settings: Settings, *extra: str) -> int:
    environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": folder, "TMPDIR": folder,
                   "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8", "OMP_NUM_THREADS": str(settings.ocr_threads)}
    command = [sys.executable, "-m", "invoicepipe.worker", str(source.resolve()), folder, str(settings.max_pages), str(settings.ocr_threads), *extra]
    try:
        return subprocess.run(command, cwd=folder, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=settings.read_timeout, check=False).returncode
    except subprocess.TimeoutExpired as error:
        raise Unreadable(f"Reading the file took longer than {settings.read_timeout} seconds and was stopped.") from error


def _own(path: Path) -> bool:
    """A file the reader wrote, and not a link by which it could have us hand out another one."""
    return path.is_file() and not path.is_symlink()


def read_file(source: Path, pages_dir: Path, settings: Settings) -> Document:
    """Read an uploaded file and leave its page pictures in ``pages_dir``. Raises ``Unreadable``."""
    with tempfile.TemporaryDirectory(prefix="invoice-read-") as folder:
        code = _run(source, folder, settings)
        answer = Path(folder, "result.json")
        if code != 0 or not _own(answer):
            raise Unreadable("The file could not be read. It may be damaged.")
        result = json.loads(answer.read_text(encoding="utf-8"))
        if "error" in result:
            raise Unreadable(result["error"])
        pages_dir.mkdir(parents=True, exist_ok=True)
        for picture in Path(folder).glob("page-*.jpg"):
            if _own(picture):
                shutil.move(str(picture), pages_dir / picture.name)
        return Document.from_json(result["document"])


def split_file(source: Path, ranges: list[tuple[int, int]], settings: Settings) -> list[bytes]:
    """Take a PDF apart, one file per range of pages. Raises ``Unreadable``."""
    with tempfile.TemporaryDirectory(prefix="invoice-split-") as folder:
        code = _run(source, folder, settings, *(f"{a}-{b}" for a, b in ranges))
        parts = [Path(folder, f"part-{i}.pdf") for i in range(1, len(ranges) + 1)]
        if code != 0 or not all(_own(p) for p in parts):
            raise Unreadable("The file holds several documents and could not be taken apart.")
        return [p.read_bytes() for p in parts]
