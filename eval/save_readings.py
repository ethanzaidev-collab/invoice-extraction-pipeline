"""Read every invoice of a split once and save the words: python eval/save_readings.py dev"""

from __future__ import annotations

import argparse
import gzip
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor

from common import DATA, load, readings_path


def one(path: str) -> dict:
    from invoicepipe.reader import Limits, read

    return read((DATA / path).read_bytes(), Limits(ocr_threads=2)).to_json()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=("dev", "test"))
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    records = load(f"truth/{args.split}.json")
    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        documents = list(pool.map(one, [f"corpus/{args.split}/{r['file']}" for r in records]))
    target = readings_path(args.split)
    target.parent.mkdir(exist_ok=True)
    body = json.dumps({r["id"]: d for r, d in zip(records, documents, strict=True)}, ensure_ascii=False, separators=(",", ":")).encode()
    target.write_bytes(gzip.compress(body, 9, mtime=0))
    print(f"{len(records)} invoices, {target.stat().st_size / 1e6:.1f} MB in {target}")


if __name__ == "__main__":
    main()
