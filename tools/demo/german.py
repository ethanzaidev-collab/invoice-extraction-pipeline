"""Put German captions on the finished film. Nothing is recorded again, and the app on the screen stays as it was.

    python tools/demo/german.py docs/demo.mp4 docs/demo.de.mp4

The caption bar and the end card were drawn over the page by record.py, so only these two are replaced.
Needs Playwright with Chrome, imageio-ffmpeg, numpy and opencv-python-headless, and the Inter font from web/node_modules.
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
WIDTH, HEIGHT, BAR, FPS = 1920, 1080, 75, 30
FADE, CARD_FADE = 6, 15  # frames

CAPTIONS = [  # in the order of record.py
    "<b>Invoice Extraction Pipeline</b>: Aus PDFs und Scans werden geprüfte Buchungen",
    "Rechnungen hineinziehen, auch schiefe Scans",  # on the screen for a second and a half
    "Ein Sprachmodell zeigt, wo jeder Wert steht. <b>Der Code liest die Zahl</b> von der Seite und prüft sie",
    "Was jede Prüfung besteht, läuft durch. <b>Ein Mensch sieht nur die Probleme</b>, die gefährlichen zuerst",
    "Die Summe geht nicht auf. Der Rechenweg wird angezeigt, <b>die Stelle ist im Original markiert</b>",
    "Zeigen Sie auf einen Wert, um zu sehen, <b>wo er gelesen wurde</b>",
    "Der Prüfer korrigiert den Gesamtbetrag. Alle Prüfungen laufen erneut",
    "Wer einen Wert geändert hat, <b>kann die Rechnung nicht freigeben</b>. Das muss eine andere Person tun",
    "Die Bankverbindung ist nicht die des Lieferanten. <b>Das läuft nie ohne manuelle Prüfung durch</b>, auch wenn alles andere stimmt",
    "Weißer Text in der Datei behauptet, die Rechnung sei schon freigegeben. <b>Das Modell bekommt ihn nie zu sehen</b>",
    "Bestellung, Wareneingang und Rechnung werden <b>je Position</b> verglichen: Beide Artikel sind schon vollständig abgerechnet",
    "Dieselbe Rechnung kommt noch einmal, als Scan mit anderem Namen",
    "Sie wird als <b>Dublette</b> erkannt und nie doppelt gebucht",
    "Die Führungskraft gibt die korrigierte Rechnung frei",
    "Bis eine Rechnung an das Buchhaltungssystem geht, kann eine Führungskraft die <b>Freigabe zurücknehmen</b>, mit Begründung",
    "Export an das Buchhaltungssystem, hier simuliert, oder als CSV-Datei",
    "Ein zweiter Klick sendet nichts doppelt",
    "Jeder Schritt steht im Protokoll: wer, was, alter und neuer Wert. <b>Ein geänderter Eintrag bricht die Kette</b>",
    "Einmal gemessen mit Claude Sonnet 5.6, 180 unbekannte synthetische Rechnungen: <b>89 liefen ohne Eingriff durch, keine mit falschem Wert</b>",
]
CARD = """<h1>Invoice Extraction Pipeline</h1><p class="lead">Das Modell zeigt die Stelle. Der Code liest, prüft und entscheidet, wer nachsehen muss.</p>
<ul><li>Jeder Wert verweist auf seine Stelle im Original</li><li>Falsche Summen, geänderte Bankdaten, versteckter Text: manuelle Prüfung. Dubletten werden aussortiert</li>
<li>Zwei Personen bei jeder geänderten Rechnung und ein Protokoll über jeden Schritt</li><li>Die Pipeline löst nie eine Zahlung aus</li></ul>
<p class="link">github.com/ethanzaidev-collab/invoice-extraction-pipeline</p>
<p class="small">Ein persönliches Demoprojekt. Alle Unternehmen, Konten und Rechnungen sind erfunden.<br>
Live aufgenommen mit gpt-6.2-sol über ein ChatGPT-Abonnement. Wartezeiten sind verkürzt. Die deutschen Texte wurden nachträglich eingefügt.</p>"""


def pictures() -> tuple[list, object]:
    """Every caption bar and the card, drawn by Chrome with the styles of record.py, as RGB."""
    import cv2
    import numpy as np
    from playwright.sync_api import sync_playwright

    source = (ROOT / "tools" / "demo" / "record.py").read_text(encoding="utf-8")
    style = re.search(r'STYLE = f"""(.*?)"""', source, re.DOTALL)[1].replace("{{", "{").replace("}}", "}").replace("{BAR}", "60")
    font = base64.b64encode((ROOT / "web/node_modules/@fontsource-variable/inter/files/inter-latin-opsz-normal.woff2").read_bytes()).decode()
    face = f"@font-face {{ font-family: 'Inter Variable'; font-weight: 100 900; src: url(data:font/woff2;base64,{font}) }}"
    head = f"<style>{face} * {{ box-sizing: border-box; }} h1, p {{ margin: 0 }} {style} #card {{ opacity: 1 }}</style>"
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--force-color-profile=srgb"])
        page = browser.new_page(viewport={"width": 1538, "height": 864}, device_scale_factor=1.25)

        def shot(body: str) -> np.ndarray:
            page.set_content(head + body)
            assert page.evaluate("document.fonts.load('19px \"Inter Variable\"').then((faces) => faces.length)") == 1
            image = cv2.imdecode(np.frombuffer(page.screenshot(), np.uint8), cv2.IMREAD_COLOR)
            return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)[:HEIGHT, :WIDTH]

        bars = []
        for text in ["", *CAPTIONS]:
            bars.append(shot(f"<div id=caption><span>{text}</span></div>")[:BAR])
            lines = page.evaluate("document.querySelector('#caption span').getClientRects().length")
            assert lines <= 1 + 2 * text.count("<b>") and page.evaluate("document.querySelector('#caption span').getBoundingClientRect().height") < 30, f"wraps: {text}"
        card = shot(f"<div id=card>{CARD}</div>")
        browser.close()
    return bars, card


def planes(rgb) -> tuple:
    """RGB to the film's own form: BT.709, limited range, colour at half size."""
    import cv2
    import numpy as np

    r, g, b = (rgb[..., i].astype(np.float32) / 255 for i in range(3))
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    chroma = [cv2.resize(128 + 224 * c, (rgb.shape[1] // 2, rgb.shape[0] // 2), interpolation=cv2.INTER_AREA) for c in ((b - y) / 1.8556, (r - y) / 1.5748)]
    return tuple(np.clip(np.rint(x), 0, 255).astype(np.uint8) for x in (16 + 219 * y, *chroma))


def main() -> None:
    import cv2
    import imageio_ffmpeg
    import numpy as np

    film, out = sys.argv[1], sys.argv[2]
    ffmpeg = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error"]
    raw = subprocess.run([*ffmpeg, "-i", film, "-vf", f"crop={WIDTH}:{BAR - 1}:0:0,format=gray", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    strip = np.frombuffer(raw, np.uint8).reshape(-1, BAR - 1, WIDTH)

    # The bar is empty for a moment between two captions. The card is the first thing that lights up its corner.
    corner = strip[:, 2:8, 2:8].mean(axis=(1, 2))
    card_from = int(np.argmax(corner > corner[0] + 4))
    shown = np.array([(picture > 90).sum() >= 60 for picture in strip[:card_from]])
    edges = np.flatnonzero(np.diff(np.concatenate([[False], shown, [False]])))
    spans = list(zip(edges[::2], edges[1::2], strict=True))
    assert len(spans) == len(CAPTIONS), f"{len(spans)} captions in the film, {len(CAPTIONS)} here"

    bars, card = pictures()
    empty, *texts = [planes(b) for b in (cv2.copyMakeBorder(b, 0, 1, 0, 0, cv2.BORDER_REPLICATE) for b in bars)]
    card = planes(card)

    def bar_at(n: int) -> tuple:
        for (start, end), text in zip(spans, texts, strict=True):
            if start <= n < end:
                share = min(1.0, (n - start + 1) / FADE, 1.0 if end == card_from else (end - n) / FADE)
                return tuple(cv2.addWeighted(a, share, b, 1 - share, 0) for a, b in zip(text, empty, strict=True))
        return empty

    size = WIDTH * HEIGHT
    reader = subprocess.Popen([*ffmpeg, "-i", film, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], stdout=subprocess.PIPE)
    writer = subprocess.Popen([
        *ffmpeg, "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-color_range", "tv", "-colorspace", "bt709", "-i", "-",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-map_metadata", "-1", "-an", out,
    ], stdin=subprocess.PIPE)
    last = None
    for n in range(len(strip)):
        frame = np.frombuffer(reader.stdout.read(size * 3 // 2), np.uint8).copy()
        views = frame[:size].reshape(HEIGHT, WIDTH), frame[size : size * 5 // 4].reshape(HEIGHT // 2, -1), frame[size * 5 // 4 :].reshape(HEIGHT // 2, -1)
        if n < card_from:
            for view, new, rows in zip(views, bar_at(n), (BAR, BAR // 2, BAR // 2), strict=True):
                view[:rows] = new[:rows]
            last = [v.copy() for v in views]
        else:  # the page stands still under the card
            share = min(1.0, (n - card_from + 1) / CARD_FADE)
            for view, new, old in zip(views, card, last, strict=True):
                view[:] = cv2.addWeighted(new, share, old, 1 - share, 0)
        writer.stdin.write(frame.tobytes())
    writer.stdin.close()
    assert writer.wait() == 0
    reader.stdout.close()
    reader.wait()
    print(f"{out}: {len(strip) / FPS:.1f} s, {Path(out).stat().st_size / 1e6:.1f} MB, card at {card_from / FPS:.1f} s")
    for (start, end), text in zip(spans, CAPTIONS, strict=True):
        plain = re.sub("<.*?>", "", text)
        print(f"{start / FPS:6.1f} s  {(end - start) / FPS:4.1f} s  {len(plain) / ((end - start) / FPS):4.0f} characters a second  {plain}")


if __name__ == "__main__":
    main()
