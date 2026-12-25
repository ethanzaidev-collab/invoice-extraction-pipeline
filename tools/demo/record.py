"""Record the demo: drive the running app in Chrome and keep every picture the browser paints, with its time.

    python tools/demo/record.py TAKE_DIR                  the app has to run on port 8230 with an empty database
    python tools/demo/build.py TAKE_DIR docs/demo.mp4     turns the take into a film

Needs Playwright with Chrome. The caption bar, the pointer and the end card are drawn over the page
by this script. Everything else on the screen is the app at work.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent.parent
URL = "http://127.0.0.1:8230/"
SCALE, WIDTH, HEIGHT, BAR = 1.25, 1538, 864, 60  # Chrome rounds a window up to these two extra points, build.py cuts them off
FIRST = ("S-01.pdf", "S-02.pdf", "S-03.pdf", "S-04.pdf", "S-05.pdf", "S-07.pdf", "S-08.pdf", "S-14.pdf", "S-18.pdf")
AGAIN = "S-06.jpg"

STYLE = f"""
body {{ padding-top: {BAR}px; }}
.side, .review {{ height: calc(100dvh - {BAR}px) !important; }}
.side {{ top: {BAR}px !important; }}
#caption {{ position: fixed; inset: 0 0 auto 0; height: {BAR}px; z-index: 1000; display: grid; place-items: center; padding: 0 40px; background: #14161f; color: #c9cdd8;
  font: 450 19px/1.3 "Inter Variable", Inter, sans-serif; letter-spacing: -0.01em; text-align: center; }}
#caption span {{ transition: opacity 0.2s; }} #caption b {{ color: #fff; font-weight: 620; }}
#pointer {{ position: fixed; left: 0; top: 0; z-index: 1001; width: 22px; height: 22px; pointer-events: none; transform: translate(700px, 500px); }}
#pointer.down::after {{ content: ""; position: absolute; left: -13px; top: -13px; width: 30px; height: 30px; border-radius: 50%; background: rgb(47 84 235 / 0.28); }}
#card {{ position: fixed; inset: 0; z-index: 1002; display: grid; align-content: center; justify-items: start; padding: 0 190px; background: #fff; color: #16181f; opacity: 0; transition: opacity 0.5s;
  font: 450 21px/1.5 "Inter Variable", Inter, sans-serif; }}
#card h1 {{ font-size: 54px; line-height: 1.1; font-weight: 660; letter-spacing: -0.035em; }}
#card .lead {{ font-size: 25px; color: #5b6070; margin: 14px 0 34px; }}
#card ul {{ list-style: none; margin: 0 0 36px; padding: 0; width: 100%; border-top: 1px solid #e3e5ec; }}
#card li {{ padding: 12px 0; border-bottom: 1px solid #e3e5ec; }}
#card .link {{ font-weight: 620; font-size: 23px; color: #2f54eb; }}
#card .small {{ font-size: 16px; color: #5b6070; margin-top: 12px; max-width: none; }}
"""

SETUP = """() => {
  const bar = document.createElement('div'); bar.id = 'caption'; bar.innerHTML = '<span></span>'; document.body.appendChild(bar);
  const pointer = document.createElement('div'); pointer.id = 'pointer';
  pointer.innerHTML = '<svg viewBox="0 0 22 22" width="22" height="22"><path d="M2 1.5v16.2l4.3-4 2.7 6.2 3-1.3-2.7-6.1h5.9z" fill="#14161f" stroke="#fff" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  document.body.appendChild(pointer);
  addEventListener('mousemove', (e) => { pointer.style.transform = `translate(${e.clientX}px, ${e.clientY}px)`; }, true);
  addEventListener('mousedown', () => pointer.classList.add('down'), true);
  addEventListener('mouseup', () => setTimeout(() => pointer.classList.remove('down'), 160), true);
}"""


async def main() -> None:
    out = Path(sys.argv[1])
    (out / "frames").mkdir(parents=True, exist_ok=True)
    frames: list[dict] = []
    waits: list[dict] = []
    moments: list[dict] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True, args=["--hide-scrollbars", "--force-color-profile=srgb", f"--force-device-scale-factor={SCALE}", "--window-size=1535,950"])
        context = await browser.new_context(no_viewport=True, color_scheme="light", bypass_csp=True, accept_downloads=True)
        page = await context.new_page()
        faults: list[str] = []
        page.on("console", lambda m: faults.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: faults.append(str(e)))
        await page.goto(URL)
        await page.locator(".signin li button").first.wait_for()
        await page.add_style_tag(content=STYLE)
        await page.evaluate(SETUP)
        size = await page.evaluate("[innerWidth, innerHeight, devicePixelRatio]")
        assert size == [WIDTH, HEIGHT, SCALE], size
        who = await (await page.request.get(URL + "api/demo")).json()
        model = who["extractor"]
        by = model.replace("(", "through a ").replace(")", "") if who["plan"] else model

        cdp = await context.new_cdp_session(page)

        async def on_frame(event: dict) -> None:
            name = f"{len(frames):06d}.jpg"
            (out / "frames" / name).write_bytes(base64.b64decode(event["data"]))
            frames.append({"file": name, "t": time.time()})
            await cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

        tasks = set()

        def keep(event: dict) -> None:
            task = asyncio.ensure_future(on_frame(event))
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        cdp.on("Page.screencastFrame", keep)
        at = [700.0, 500.0]

        async def pause(seconds: float) -> None:
            await page.wait_for_timeout(int(seconds * 1000))

        def still(name: str) -> None:
            moments.append({"name": name, "t": time.time()})

        async def caption(html: str) -> None:
            await page.evaluate("""(html) => { const c = document.querySelector('#caption span'); c.style.opacity = 0; setTimeout(() => { c.innerHTML = html; c.style.opacity = 1; }, 200); }""", html)
            await pause(0.35)

        async def go(target, x: float = 0.5, y: float = 0.5) -> None:
            """Move the pointer the way a hand does: fast at first, slow at the end."""
            await target.scroll_into_view_if_needed()
            box = await target.bounding_box()
            goal = (box["x"] + box["width"] * x, box["y"] + box["height"] * y)
            start, steps = tuple(at), 26
            for i in range(1, steps + 1):
                share = 1 - (1 - i / steps) ** 3
                await page.mouse.move(start[0] + (goal[0] - start[0]) * share, start[1] + (goal[1] - start[1]) * share)
                await pause(0.016)
            at[:] = goal

        async def beside(selector: str) -> None:
            """Onto a box, in the empty corner beside its title, so that the pointer covers no word."""
            await go(page.locator(selector).first, x=0.95, y=0.13)

        async def click(target, after: float = 0.6, **where: float) -> None:
            await go(target, **where)
            await pause(0.15)
            await page.mouse.down()
            await pause(0.07)
            await page.mouse.up()
            await pause(after)

        async def drop(names: tuple[str, ...]) -> None:
            """The files arrive through the page's own drag and drop, as from a folder."""
            files = [{"name": n, "data": base64.b64encode((ROOT / "data" / "samples" / n).read_bytes()).decode()} for n in names]
            await page.evaluate("""(files) => { const held = new DataTransfer();
                for (const f of files) held.items.add(new File([Uint8Array.from(atob(f.data), (c) => c.charCodeAt(0))], f.name));
                window.__fire = (type) => document.querySelector('main.page').dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: held })); }""", files)
            await page.evaluate("window.__fire('dragover')")
            await pause(1.3)
            await page.evaluate("window.__fire('drop')")

        async def rows() -> list[dict]:
            return await (await page.request.get(URL + "api/invoices")).json()

        async def read_all(count: int) -> None:
            await pause(1.6)
            began = time.time()
            while True:
                now = await rows()
                if len(now) >= count and all(r["status"] not in ("received", "reading") for r in now):
                    break
                await pause(0.4)
            await pause(1.0)
            waits.append({"from": began, "to": time.time() - 0.2})

        async def open_row(vendor: str) -> None:
            await click(page.locator(".rows .row", has_text=vendor).first, after=0.9, x=0.25)
            await page.locator(".alert").first.wait_for()

        async def back() -> None:
            await click(page.get_by_role("link", name="Back to the list"), after=0.7)

        async def change_user(name: str) -> None:
            await click(page.get_by_role("button", name="Switch user"), after=0.8)
            await click(page.locator(".signin li button", has_text=name), after=1.0)

        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 2000, "maxHeight": 1200, "everyNthFrame": 1})
        await caption("<b>Invoice Extraction Pipeline</b>: PDFs and scans in, checked ledger entries out")
        await pause(1.8)
        await click(page.locator(".signin li button", has_text="Ravi Osei"), after=0.9)
        await caption("Drop in invoices as they come: different layouts, two pages, a crooked scan, an e-invoice")
        await drop(FIRST)
        await caption("A language model says where each value stands. <b>Code reads the number</b> from the page and checks it")
        await read_all(len(FIRST))
        await caption("What passes every check goes through. <b>A person sees only the problems</b>, the dangerous ones first")
        still("list")
        await pause(4.6)

        await open_row("Ostrapeak")
        await caption("The parts do not add up to the total. The sum is shown, and <b>the place is marked on the original</b>")
        await beside(".alert")
        still("sum")
        await pause(3.4)
        await caption("Point at any value to see <b>where it was read</b>")
        for name in (".facts .invoice_number .cell", ".facts .due_date .cell", ".facts .bank_account .cell"):
            await go(page.locator(name))
            await pause(0.75)
        total = page.locator(".grand button.cell")
        await caption("The reviewer corrects the total. All checks run again")
        await click(total, after=0.5)
        await click(total, after=0.4)
        await page.keyboard.press("Control+A")
        await page.keyboard.type("389.92", delay=70)
        await pause(0.4)
        await page.keyboard.press("Enter")
        await pause(1.2)
        await page.evaluate("document.querySelector('.panel').scrollTo({ top: 0, behavior: 'smooth' })")
        await caption("Whoever changed a value <b>cannot approve the invoice</b>. A second person has to")
        still("second person")
        await pause(3.6)
        await back()

        await open_row("Tallowquist")
        await caption("The bank account is not the vendor's. <b>This never passes on its own</b>, however clean the rest is")
        await beside(".alert")
        still("account")
        await pause(4.4)
        await back()

        await open_row("Cobbleray")
        await caption("White text in the file claims the invoice is already approved. <b>The model never gets to see it</b>")
        await beside(".alert")
        still("hidden")
        await pause(4.8)
        await back()

        await open_row("Wrenmoot")
        await caption("Order, delivery and invoice are compared <b>line by line</b>: both items were billed in full before")
        await beside(".alert")
        still("order")
        await pause(4.6)
        await back()

        await caption("The same invoice arrives again, as a scan with another name")
        await drop((AGAIN,))
        await read_all(len(FIRST) + 1)
        await click(page.locator(".side nav a", has_text="Set aside"), after=0.7)
        await caption("It is recognised as a <b>duplicate</b> and never booked twice")
        await go(page.locator(".rows .row").first, x=0.71)
        still("duplicate")
        await pause(3.0)

        await caption("The manager approves the corrected invoice")
        await change_user("Mara Voss")
        await open_row_plain(page, click, "Ostrapeak")
        await click(page.locator(".decide > button.main"), after=1.3)
        still("approved")
        await pause(1.0)
        await caption("Until an invoice has left for the ledger, a manager can <b>take it back</b>, with a reason")
        await click(page.get_by_role("button", name="Take back"), after=1.2)
        still("take back")
        await pause(2.0)
        await click(page.get_by_role("button", name="Cancel"), after=0.5)
        await click(page.get_by_role("link", name="Back to the list"), after=0.8)
        await caption("Accepted invoices go to the ledger, here a stand-in, or to a CSV file")
        await click(page.get_by_role("button", name="to the ledger"), after=2.4)
        still("sent")
        await caption("A second click sends nothing twice")
        await click(page.get_by_role("button", name="to the ledger"), after=2.6)

        await click(page.locator(".side nav a", has_text="Activity log"), after=0.5)
        await caption("Every step is logged: who, what, from what to what. <b>A changed entry breaks the chain</b>")
        still("log")
        await pause(3.8)
        await click(page.locator(".side nav a", has_text="Accuracy"), after=0.5)
        await caption("Measured once with Claude Sonnet 5.6 on 180 unseen synthetic invoices: <b>89 passed alone, none with a wrong value</b>")
        still("accuracy")
        await pause(5.0)

        await page.evaluate("""(model) => { const d = document.createElement('div'); d.id = 'card';
            d.innerHTML = `<h1>Invoice Extraction Pipeline</h1><p class="lead">The model points. Code reads, checks and decides who has to look.</p>
              <ul><li>Every value is traced to its place on the original</li><li>Wrong sums, changed accounts and hidden text go to a person, duplicates are set aside</li>
              <li>Two people on every changed invoice, and a log of every step</li><li>It never starts a payment</li></ul>
              <p class="link">github.com/ethanzaidev-collab/invoice-extraction-pipeline</p>
              <p class="small">A personal demo project. All companies, accounts and invoices are invented.<br>Recorded live with ${model}. Waiting times are shortened.</p>`;
            document.body.appendChild(d); requestAnimationFrame(() => { d.style.opacity = 1; }); document.getElementById('pointer').remove(); }""", by)
        await pause(6.0)
        still("end")
        await cdp.send("Page.stopScreencast")
        await pause(0.4)
        frames.append({"file": frames[-1]["file"], "t": time.time()})  # holds the last picture
        found = await rows()
        await browser.close()
    (out / "take.json").write_text(json.dumps({"model": model, "frames": frames, "waits": waits, "moments": moments, "faults": faults, "rows": found}, indent=1), encoding="utf-8")
    print(f"{len(frames)} pictures, {frames[-1]['t'] - frames[0]['t']:.1f} s, of these {sum(w['to'] - w['from'] for w in waits):.1f} s waiting, read by {model}")
    print("faults:", faults)
    for row in found:
        print(f"  {row['filename']:10} {row['status']:12} {row['total'] or '':>10}  {(row['issue'] or {}).get('title', '')}")


async def open_row_plain(page, click, vendor: str) -> None:
    await click(page.locator(".rows .row", has_text=vendor).first, after=1.0, x=0.25)
    await page.locator(".decide > button.main").wait_for()


asyncio.run(main())
