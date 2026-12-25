"""Put saved replies through the real pipeline and grade them. No key needed.

    python eval/replay_eval.py eval/blind_run_dev.json --split dev
    python eval/replay_eval.py --offline --split dev        # the offline rules, for comparison
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from blind_prompt import request_name, user_message
from common import ROOT, grade, load_readings, run_others, run_split, show

from invoicepipe.config import Settings
from invoicepipe.words import Document


def answers_from(path: Path, split: str) -> tuple[dict, dict, set[str] | None]:
    saved = json.loads(path.read_text(encoding="utf-8"))
    replies, readings = saved["replies"], load_readings(split)
    names = {request_name(key): key for key in readings}
    if strangers := set(replies) - set(names):
        raise SystemExit(f"{path} holds replies to requests that are not in this split, such as {min(strangers)}.")
    asked = {names[name] for name in saved["asked"]} if "asked" in saved else None
    return {key: replies.get(request_name(key)) for key in readings}, {key: user_message(Document.from_json(doc))[1] for key, doc in readings.items()}, asked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--details", action="store_true", help="list every invoice that was read wrong or went elsewhere")
    parser.add_argument("--publish", action="store_true", help="write the result to eval/results.json, which the app shows")
    parser.add_argument("--min-total", type=int, help="fail when fewer totals than this are right")
    args = parser.parse_args()
    if args.offline:
        from invoicepipe.extract.offline import OfflineExtractor

        extractor = OfflineExtractor(Settings().buyer_name)
        answers, masked = {key: extractor.extract(Document.from_json(doc)).answer for key, doc in load_readings(args.split).items()}, {}
        asked = None
        about = {"model": "offline rules", "date": ""}
    else:
        if args.file is None:
            parser.error("name a file with replies, or use --offline")
        answers, masked, asked = answers_from(args.file, args.split)
        about = json.loads(args.file.read_text(encoding="utf-8"))["about"]
    report = {**about, "split": args.split, **grade(run_split(args.split, answers, masked, asked), run_others(args.split, answers, asked))}
    print(show(report))
    if args.details:
        for item in report["details"]:
            print(json.dumps(item, ensure_ascii=False))
    if args.publish:
        target = ROOT / "eval" / "results.json"
        old = json.loads(target.read_text(encoding="utf-8"))["reports"] if target.exists() else []
        if args.split == "test" and any(r["split"] == "test" for r in old):
            raise SystemExit("The test split is measured once, and its first result is already published in eval/results.json.")
        reports = [r for r in old if r["split"] != args.split] + [{k: v for k, v in report.items() if k != "details"}]
        target.write_text(json.dumps({"reports": sorted(reports, key=lambda r: r["split"], reverse=True)}, indent=1) + "\n", encoding="utf-8")
    totals = sum(s["right"] for s in report["fields"]["Total"].values())
    if report["passed_wrong"] or (args.min_total is not None and totals < args.min_total):
        sys.exit(1)


if __name__ == "__main__":
    main()
