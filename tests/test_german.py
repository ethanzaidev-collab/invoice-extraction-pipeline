"""The German texts carry the same figures as the English ones, line by line, and every known limit."""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORDS = {
    "en": "two three four five six seven eight nine ten eleven twelve",
    "de": "zwei drei vier fünf sechs sieben acht neun zehn elf zwölf",
}
MONTHS = {
    "en": "January February March April May June July August September October November December",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
}
# The German README is shorter. Sections given in full have to agree line by line; from the others it may leave things out, never add.
FULL = {"Demo": "Demo", "Ergebnisse": "Results", "Bekannte Grenzen": "Known limits"}
SHORTENED = {"": "", "Was die Pipeline tut": "What it does", "Starten": "Run it", "Lizenz": "License"}
RESULTS_END = "The saved replies go through the real checks"  # how to repeat the run is told in English only


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def figures(text: str, language: str) -> list[str]:
    """Every figure in reading order, digits or words, in one notation. Link targets and the name of the four-eyes principle do not count."""
    named = {w: str(n) for n, w in enumerate(WORDS[language].split(), 2)}
    if language == "de":
        named |= {f"{w}mal": n for w, n in list(named.items())[1:]}  # "three times" is "dreimal"; "twice" and "zweimal" are left out
    named |= {m.lower(): f"month {n}" for n, m in enumerate(MONTHS[language].split(), 1)}
    group, point = (",", ".") if language == "en" else (".", ",")
    out = []
    for token in re.findall(r"\d[\d.,]*\d|\d|[^\W\d_]+", re.sub(r"\]\([^)]*\)|Vier-Augen-Prinzip", "]", text)):
        if not token[0].isdigit():
            if token.lower() in named and (token[0].isupper() or not named[token.lower()].startswith("month")):  # not "may"
                out.append(named[token.lower()])
        elif re.fullmatch(rf"\d{{1,3}}(\{group}\d{{3}})+(\{point}\d+)?", token):
            out.append(token.replace(group, "").replace(point, "."))
        else:
            out.append(re.sub(r"(?<=\d),(?=\d)", ".", token) if language == "de" else token)
    return out


def sections(text: str) -> dict[str, str]:
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {"": parts[0], **dict(zip(parts[1::2], parts[2::2], strict=True))}


def lines_with_figures(text: str, language: str) -> list[list[str]]:
    return [f for line in text.splitlines() if (f := figures(line, language))]


def bullets(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("- ")]


def test_figures_are_read_alike_in_both_languages():
    english = "On 25 December 2026, 1,289 of 1,318 were right, 99.4% of them. Three times with Python 3.11 at 1,596.65; it may be [four](x9.md)."
    german = "Am 25. Dezember 2026 waren 1.289 von 1.318 richtig, 99,4 % davon. Dreimal mit Python 3.11 bei 1.596,65; vielleicht [vier](x8.md)."
    assert figures(english, "en") == figures(german, "de") == ["25", "month 12", "2026", "1289", "1318", "99.4", "3", "3.11", "1596.65", "4"]


@pytest.mark.parametrize("german", FULL)
def test_a_section_given_in_full_has_the_same_figures_in_every_line(german):
    de, en = sections(read("README.de.md"))[german], sections(read("README.md"))[FULL[german]]
    if german == "Ergebnisse":
        assert en.count(RESULTS_END) == 1
        en = en.split(RESULTS_END)[0]
    found = lines_with_figures(de, "de")
    assert found == lines_with_figures(en, "en")
    assert found, "otherwise the comparison proves nothing"


def test_a_shortened_text_adds_no_figure():
    de, en = sections(read("README.de.md")), sections(read("README.md"))
    assert set(de) == set(FULL) | set(SHORTENED), "a new section has to be compared as well"
    for german, english in SHORTENED.items():
        assert set(figures(de[german], "de")) <= set(figures(en[english], "en")), german


def test_the_commands_and_the_address_are_the_same():
    def start(text: str) -> tuple[str, str]:
        return re.search(r"```bash\n.*?```", text, re.DOTALL)[0], re.search(r"http://127[\d.:]+", text)[0]

    assert start(sections(read("README.de.md"))["Starten"]) == start(sections(read("README.md"))["Run it"])


def test_no_known_limit_is_left_out():
    de, en = (bullets(sections(read(name))[title]) for name, title in (("README.de.md", "Bekannte Grenzen"), ("README.md", "Known limits")))
    assert len(de) == len(en) > 20
    for german, english in zip(de, en, strict=True):
        assert figures(german, "de") == figures(english, "en"), german


def test_the_german_portfolio_entry_has_the_same_figures():
    de, en = read("docs/portfolio_entry_de.md"), read("docs/upwork_portfolio_entry.md")

    def paragraph(text: str, start: str) -> str:
        (found,) = [line for line in text.splitlines() if line.startswith(start)]
        return found

    description = "Rechnungen kommen als PDF"
    for german, english in ((description, "Invoices come in as PDFs"), ("**Problem.**", "**Problem.**"), ("**Lösung.**", "**Solution.**"), ("**Ergebnis.**", "**Result.**"), ("**Technik.**", "**Stack.**")):
        assert figures(paragraph(de, german), "de") == figures(paragraph(en, english), "en"), german
    assert set(figures(de, "de")) <= set(figures(en, "en"))
    assert len(paragraph(de, description)) <= 600


def test_both_languages_say_that_it_is_a_demo_and_link_to_each_other():
    de, en = read("README.de.md"), read("README.md")
    assert "personal demo project on synthetic data" in sections(en)[""]
    assert "persönliches Demoprojekt mit synthetischen Daten" in sections(de)[""]
    assert "persönliches Demoprojekt mit synthetischen Daten" in read("docs/portfolio_entry_de.md")
    assert "](README.de.md)" in sections(en)[""] and "](README.md)" in sections(de)[""]


def test_the_german_film_has_a_caption_for_each_english_one():
    spec = importlib.util.spec_from_file_location("german_film", ROOT / "tools" / "demo" / "german.py")
    film = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(film)
    english = re.findall(r'await caption\("(.*)"\)', read("tools/demo/record.py"))
    assert len(film.CAPTIONS) == len(english) > 10
    for number, (de, en) in enumerate(zip(film.CAPTIONS, english, strict=True)):
        if number == 1:  # shortened, it is on the screen for a second and a half
            assert not figures(de, "de")
        else:
            assert figures(de, "de") == figures(en, "en"), de
    assert "gpt-6.2-sol" in film.CARD and "gpt-6.2-sol" in sections(read("README.md"))["Demo"]
    assert "](docs/demo.de.mp4)" in read("README.de.md") and (ROOT / "docs" / "demo.de.mp4").exists()
