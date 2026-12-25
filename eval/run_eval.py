"""Measure a real model through its API. Needs a key and costs money.

    ANTHROPIC_API_KEY=... python eval/run_eval.py dev --limit 10

Writes the replies in the same form as a blind run, so replay_eval.py can grade them again later.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from blind_prompt import order, request_name
from common import ROOT, load_readings
from dotenv import load_dotenv

from invoicepipe.config import Settings
from invoicepipe.extract import ExtractorError, choose_provider, get_extractor
from invoicepipe.words import Document


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", choices=("dev", "test"))
    parser.add_argument("--limit", type=int, default=0, help="only the first so many invoices")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    if choose_provider() == "chatgpt":
        raise SystemExit("A ChatGPT plan is for a person who reads invoices, not for hundreds of requests in a row. Use an API key.")
    extractor = get_extractor(Settings(masks=frozenset({"accounts", "emails", "phones"})))
    if extractor.offline:
        raise SystemExit("No model is set up. Put a key into .env, or use replay_eval.py --offline.")
    readings = load_readings(args.split)
    keys = order(args.split)[: args.limit or None]

    def ask(key: str):
        try:
            return extractor.extract(Document.from_json(readings[key]))
        except ExtractorError as error:
            print(f"{request_name(key)}: {error}")
            return None

    with ThreadPoolExecutor(4) as pool:
        found = dict(zip(keys, pool.map(ask, keys), strict=True))
    used = [x.usage for x in found.values() if x]
    target = args.out or ROOT / "eval" / f"live_run_{args.split}.json"
    about = {"model": extractor.name, "date": date.today().isoformat(), "how": "API, one request per invoice"}
    target.write_text(json.dumps({"about": about, "asked": [request_name(k) for k in keys], "replies": {request_name(k): x.answer for k, x in found.items() if x}}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(used)} replies, {sum(u['input_tokens'] for u in used):,} tokens read and {sum(u['output_tokens'] for u in used):,} written, saved in {target}")


if __name__ == "__main__":
    main()
