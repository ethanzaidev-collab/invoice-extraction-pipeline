"""Join the stand-in's answer files into eval/blind_run_<split>.json. The replies are not touched.

    python eval/join_blind.py test var/blind --model "Claude Sonnet 5.6" --date 2026-12-25

The folder holds test-01.txt, the prompt of the first batch as printed by blind_prompt.py, and
test-01.json, the answer to it, and so on. A request without a usable reply is kept as asked and
unanswered, which counts as wrong.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from blind_prompt import prompt_digest
from common import ROOT


def join(split: str, folder: Path) -> tuple[list[str], dict]:
    asked: list[str] = []
    replies: dict = {}
    for prompt in sorted(folder.glob(f"{split}-[0-9][0-9].txt")):
        names = re.findall(r"^===== REQUEST (\w+) =====$", prompt.read_text(encoding="utf-8"), re.MULTILINE)
        asked += names
        answer = prompt.with_suffix(".json")
        try:
            got = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            print(f"{answer.name}: no usable answer ({error})", file=sys.stderr)
            continue
        if strangers := set(got) - set(names):
            raise SystemExit(f"{answer.name} answers requests that were not in its prompt: {', '.join(sorted(strangers))}")
        if missing := [n for n in names if n not in got]:
            print(f"{answer.name}: no reply to {', '.join(missing)}", file=sys.stderr)
        replies |= got
    return asked, replies


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", choices=("dev", "test"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()
    asked, replies = join(args.split, args.folder)
    if not asked:
        raise SystemExit("There are no prompts in this folder.")
    about = {"model": args.model, "date": args.date, "how": "blind stand-in, ten requests per session", "prompt": prompt_digest(args.split, asked)}
    target = ROOT / "eval" / f"blind_run_{args.split}.json"
    target.write_text(json.dumps({"about": about, "asked": asked, "replies": replies}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(asked)} asked, {len(replies)} answered, saved in {target.name}")


if __name__ == "__main__":
    main()
