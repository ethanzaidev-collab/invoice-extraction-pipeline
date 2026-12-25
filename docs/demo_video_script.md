# Demo video

`docs/demo.mp4` (1 min 57 s, 1920x1080, no sound, captions on screen). `tools/demo/record.py` drives the real app in Chrome and keeps every picture the browser paints, and `tools/demo/build.py` turns them into the film. The invoices were read live by gpt-6.2-sol through a ChatGPT plan. The caption bar, the pointer and the end card are drawn over the page by the script. Everything else on the screen is the app at work.

The only edit is time: the two waits for the model, 102 and 28 seconds, are played in 3.5 seconds each. The end card says so.

## What it shows

Times are approximate.

| Time | On screen | Caption |
|---|---|---|
| 0:00 | Ravi, a reviewer, signs in | Invoice Extraction Pipeline: PDFs and scans in, checked ledger entries out |
| 0:04 | Nine files are dropped on the empty page and read | Drop in invoices as they come. A language model says where each value stands. Code reads the number from the page and checks it |
| 0:11 | Three passed, six wait, three of them high risk | What passes every check goes through. A person sees only the problems, the dangerous ones first |
| 0:18 | S-05: the parts give 389.92, the invoice says 383.92 | The parts do not add up to the total. The sum is shown, and the place is marked on the original |
| 0:22 | The pointer goes over three values, and their places light up | Point at any value to see where it was read |
| 0:28 | The total is corrected, and the approve button disappears | The reviewer corrects the total. All checks run again. Whoever changed a value cannot approve the invoice. A second person has to |
| 0:39 | S-07: the account on the invoice next to the one on file | The bank account is not the vendor's. This never passes on its own, however clean the rest is |
| 0:48 | S-08: the place of the white text, and what it says | White text in the file claims the invoice is already approved. The model never gets to see it |
| 0:57 | S-18: ordered, received and billed before | Order, delivery and invoice are compared line by line: both items were billed in full before |
| 1:04 | S-06, a scan of S-01, is dropped and lands under "Set aside" | The same invoice arrives again, as a scan with another name. It is recognised as a duplicate and never booked twice |
| 1:17 | Mara, a manager, approves the corrected invoice | The manager approves the corrected invoice |
| 1:24 | The form that asks why an invoice is taken back, opened and closed again | Until an invoice has left for the ledger, a manager can take it back, with a reason |
| 1:31 | Four invoices go to the ledger, and a second click sends none | Accepted invoices go to the ledger, here a stand-in, or to a CSV file. A second click sends nothing twice |
| 1:39 | The log | Every step is logged: who, what, from what to what. A changed entry breaks the chain |
| 1:45 | The accuracy page | Measured once with Claude Sonnet 5.6 on 180 unseen synthetic invoices: 89 passed alone, none with a wrong value |
| 1:50 | End card | What it does, the repository, the model, and that waiting times are shortened |

**Checked against the known answers.** After the recording, the 530 values the app had stored for the ten files were compared with the answers of the generator. Three differ. Two are meant to: the total that Ravi corrects in the film, and the account that was planted in the data of S-14. The third is a mistake of the model. On S-03, a scan, it took the client reference QF-0031 for a purchase order number. No such order exists, so the invoice did not pass and is the sixth one waiting in the list, as "The purchase order does not fit". In three earlier takes with the same files the model made no mistake, and four invoices passed.

The accuracy on the last screen was measured with another model than the one in the film. The caption names it for that reason.

## German captions

`docs/demo.de.mp4` is the same film with German captions and a German end card. Nothing was recorded again: `tools/demo/german.py` finds the captions in the finished film and draws German ones over the bar. The app on the screen is untouched and stays English. Some German captions say less than the English ones, because the time to read them is the same.

```bash
python tools/demo/german.py docs/demo.mp4 docs/demo.de.mp4
```

It also needs `numpy` and `opencv-python-headless`, and the font in `web/node_modules`.

## Recording it again

```bash
rm -rf var
LLM_PROVIDER=chatgpt AS_OF_DATE=2026-12-22 python -m invoicepipe serve    # or a key in .env, or offline
python tools/demo/record.py /tmp/take
python tools/demo/build.py /tmp/take --sheet            # look at the stills first
python tools/demo/build.py /tmp/take docs/demo.mp4
```

It needs `playwright` with Chrome, `imageio-ffmpeg` and `pillow`, which are not in the requirements. One take is nine requests to the model. The film was recorded again on 25 December 2026, after taking back was added.
