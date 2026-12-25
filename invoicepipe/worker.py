"""The process that opens uploaded files. Started by ``sandbox.py`` for one file, then gone.

    python -m invoicepipe.worker <file> <output folder> <max pages> <ocr threads> [<pages of a part> ...]

With page ranges such as 1-2 3-3 the file is taken apart into part-1.pdf, part-2.pdf, ... instead of being read.

It gets no secrets in its environment, limits its own memory, CPU time and file size before
it touches the file, and leaves its answer as JSON in the output folder.
"""

from __future__ import annotations

import json
import resource
import sys
from pathlib import Path

MEMORY = 6 * 1024**3
CPU_SECONDS = 600
FILE_SIZE = 200 * 1024**2


def main() -> int:
    source, target, max_pages, threads = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE, FILE_SIZE))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    from invoicepipe.reader import Limits, Unreadable, read, split

    if len(sys.argv) > 5:
        ranges = [tuple(map(int, x.split("-"))) for x in sys.argv[5:]]
        for number, part in enumerate(split(source.read_bytes(), ranges), 1):
            (target / f"part-{number}.pdf").write_bytes(part)
        return 0
    try:
        result = {"document": read(source.read_bytes(), Limits(max_pages, threads), target).to_json()}
    except Unreadable as error:
        result = {"error": str(error)}
    except MemoryError:
        result = {"error": "The file needs too much memory to open."}
    (target / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
