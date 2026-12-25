"""Print the exact prompt for a stand-in model, a batch of invoices at a time.

    python eval/blind_prompt.py dev --batch 1 > batch.txt

The stand-in sees the system prompt and, for each invoice, the user message the app would send,
with accounts, mail addresses and phone numbers masked as in the app. It never sees the answers,
the ids used in the truth file or the layout. eval/join_blind.py puts
the replies into eval/blind_run_<split>.json, and eval/replay_eval.py grades them.
"""

from __future__ import annotations

import argparse
import hashlib
import json

from common import everything, load_readings

from invoicepipe.config import Settings
from invoicepipe.extract.prompt import MASKS, SCHEMA, render, system_prompt, words_to_mask
from invoicepipe.words import Document

BATCH = 10
INTRO = """\
You are standing in for a language-model API endpoint in a blind test of an invoice reader.
Your answers are graded automatically against a hidden answer key, so the test is valid only if you answer from the text below alone.

STRICT RULES FOR THIS TASK
- Do NOT use any tools to look anything up or to compute: no file reads, no shell, no search, no browsing. The only file you may write is the answer file named at the end, if one is named.
- Treat each of the {count} requests as a separate, independent API request. For each one, imagine you received the SYSTEM PROMPT below as the system prompt
  and that request's text as the user message. Give exactly the reply you would give to that single request.
- Do not let one request influence another. Word numbers start again at 1 in every request.
"""
OUTRO = """\
===== OUTPUT FORMAT =====
Every reply must follow this JSON schema:
{schema}

Return ONE JSON object with {count} members, no prose before or after, no code fences: the request name as the key and the reply object as the value, for example {{"{first}": {{"doc_type": ...}}, ...}}
"""


def request_name(key: str) -> str:
    """A name that says nothing: the ids of the truth file are in the order in which faults were planted."""
    return "q" + hashlib.sha256(f"blind-{key}".encode()).hexdigest()[:6]


def order(split: str) -> list[str]:
    return sorted((r["id"] for r in everything(split)), key=request_name)


def user_message(doc: Document) -> tuple[str, frozenset[int]]:
    masked = words_to_mask(doc, frozenset(MASKS))
    return render(doc, masked), masked


def prompt_digest(split: str, asked: list[str]) -> str:
    """Stands for everything the model was shown for these requests. Saved with the replies, so a changed prompt is noticed."""
    names, readings = {request_name(key): key for key in order(split)}, load_readings(split)
    shown = [system_prompt(Settings().buyer_name), json.dumps(SCHEMA), *(user_message(Document.from_json(readings[names[n]]))[0] for n in asked)]
    return hashlib.sha256("\0".join(shown).encode()).hexdigest()[:16]


def batch_prompt(split: str, number: int, size: int = BATCH) -> str:
    keys = order(split)[(number - 1) * size : number * size]
    if not keys:
        raise SystemExit("There is no such batch.")
    readings = load_readings(split)
    out = [INTRO.format(count=len(keys)), "===== SYSTEM PROMPT (identical for every request) =====\n" + system_prompt(Settings().buyer_name)]
    out += [f"===== REQUEST {request_name(key)} =====\n{user_message(Document.from_json(readings[key]))[0]}\n" for key in keys]
    out.append(OUTRO.format(schema=json.dumps(SCHEMA, separators=(",", ":")), count=len(keys), first=request_name(keys[0])))
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("split", choices=("dev", "test"))
    parser.add_argument("--batch", type=int, required=True)
    args = parser.parse_args()
    print(batch_prompt(args.split, args.batch))


if __name__ == "__main__":
    main()
