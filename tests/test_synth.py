"""The corpus is what the README says it is."""

from __future__ import annotations

import hashlib
import json
from collections import Counter

from conftest import DATA, load

from invoicepipe.values import account_checksum_ok
from synth import world
from synth.generate import more, plan


def test_the_files_are_the_committed_ones():
    manifest = load("manifest.json")
    assert len(manifest) == 353
    present = {str(p.relative_to(DATA)) for folder in ("corpus/dev", "corpus/test", "samples") for p in (DATA / folder).iterdir()}
    assert present == set(manifest)
    for path, digest in manifest.items():
        assert hashlib.sha256((DATA / path).read_bytes()).hexdigest() == digest, path


def test_held_out_layouts_appear_only_in_the_test_set():
    specs = plan()
    assert Counter(s.split for s in specs) == {"dev": 120, "test": 180}
    assert {s.layout for s in specs if s.split == "dev"} == set(world.SEEN)
    assert Counter(s.layout in world.HELD_OUT for s in specs if s.split == "test") == {False: 100, True: 80}
    assert len(world.SEEN) == 10 and len(world.HELD_OUT) == 4
    extra = more()
    assert Counter(s.split for s in extra) == {"dev": 12, "test": 22}
    used = {x for s in extra if s.split == "dev" for x in (s.layout, *(p.layout for p in s.parts))}
    assert used <= set(world.SEEN)


def test_the_answers_do_not_travel_with_the_files():
    for path in (p for folder in ("corpus/dev", "corpus/test", "samples") for p in (DATA / folder).iterdir()):
        data = path.read_bytes()
        assert b"truth.example" not in data and b"/URI" not in data, path.name


def test_nothing_in_the_world_could_be_real():
    for v in world.VENDORS:
        assert v.bank_account.startswith("XX") and account_checksum_ok(v.bank_account)
        assert v.domain.endswith(".example")
        assert "0000" in v.tax_id
    assert len(json.dumps(load("vendors.json"))) > 1000
