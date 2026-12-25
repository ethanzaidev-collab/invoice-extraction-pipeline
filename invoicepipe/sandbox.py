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


def read_file(source: Path, pages_dir: Path, settings: Settings) -> Document:
    """Read an uploaded file and leave its page pictures in ``pages_dir``. Raises ``Unreadable``."""
    with tempfile.TemporaryDirectory(prefix="invoice-read-") as folder:
        environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": folder, "TMPDIR": folder,
                       "PYTHONPATH": str(ROOT), "LANG": "C.UTF-8", "OMP_NUM_THREADS": str(settings.ocr_threads)}
        command = [sys.executable, "-m", "invoicepipe.worker", str(source.resolve()), folder, str(settings.max_pages), str(settings.ocr_threads)]
        try:
            done = subprocess.run(command, cwd=folder, env=environment, capture_output=True, timeout=settings.read_timeout, check=False)
        except subprocess.TimeoutExpired as error:
            raise Unreadable(f"Reading the file took longer than {settings.read_timeout} seconds and was stopped.") from error
        answer = Path(folder, "result.json")
        if done.returncode != 0 or not answer.exists():
            raise Unreadable("The file could not be read. It may be damaged.")
        result = json.loads(answer.read_text(encoding="utf-8"))
        if "error" in result:
            raise Unreadable(result["error"])
        pages_dir.mkdir(parents=True, exist_ok=True)
        for picture in Path(folder).glob("page-*.jpg"):
            shutil.move(str(picture), pages_dir / picture.name)
        return Document.from_json(result["document"])
