"""Read every invoice of a split once and save the words: python eval/save_readings.py dev

With --check nothing is saved. The files are read with the reader of today and compared with what
is saved, which shows whether a change to the reader changes what the blind run was given.
"""

from __future__ import annotations

import argparse
import gzip
import json
import multiprocessing
import sys
from concurrent.futures import ProcessPoolExecutor

from common import DATA, everything, load_readings, readings_path


def one(path: str) -> dict:
    from invoicepipe.reader import Limits, read

    return read((DATA / path).read_bytes(), Limits(ocr_threads=2)).to_json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("dev", "test"))
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--check", action="store_true", help="compare with the saved readings and save nothing")
    args = parser.parse_args()
    records = everything(args.split)
    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        documents = list(pool.map(one, [f"corpus/{args.split}/{r['file']}" for r in records]))
    if args.check:
        saved = load_readings(args.split)
        other = [r["id"] for r, d in zip(records, documents, strict=True) if d != saved[r["id"]]]
        layer = sum(p["source"] == "text" for d in documents for p in d["pages"])
        print(f"{len(records)} files, {layer} pages read from their text layer, {len(records) - len(other)} read exactly as saved" + (f", not {', '.join(other)}" if other else ""))
        sys.exit(1 if other else 0)
    target = readings_path(args.split)
    target.parent.mkdir(exist_ok=True)
    body = json.dumps({r["id"]: d for r, d in zip(records, documents, strict=True)}, ensure_ascii=False, separators=(",", ":")).encode()
    target.write_bytes(gzip.compress(body, 9, mtime=0))
    print(f"{len(records)} invoices, {target.stat().st_size / 1e6:.1f} MB in {target}")


if __name__ == "__main__":
    main()
