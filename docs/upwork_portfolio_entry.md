# Upwork portfolio entry

The figures come from the blind run described in the README. Change them if the evaluation is run again.

Upwork's form takes a title of up to 70 characters, a role of up to 100, a description of up to 600 and five skills (help centre, December 2026). The long text below does not fit the description field. It goes into a text block under the pictures.

## Title

Invoice Extraction Pipeline: PDFs and Scans to Checked Ledger Entries

## Your role

AI Developer (personal demo project, built end to end)

## Description (the field, up to 600 characters)

Invoices come in as PDFs, scans and e-invoices. An AI model only points at where each value stands on the page. Code reads the number itself, recalculates every sum and compares the invoice with the vendor file, the bank account on record, orders and earlier invoices. What passes every check goes through. The rest waits for a person, with the problem marked on the original. Blind run with Claude on 180 synthetic invoices: 89 passed alone, none with a wrong value, and all 68 planted problems were stopped. Personal demo project on synthetic data.

If the form allows only 300 characters:

An AI model reads invoices from PDFs and scans. Code checks every number against the page, the sums and the vendor's records. Blind run with Claude on 180 synthetic invoices: 89 passed alone, none with a wrong value, and all 68 planted problems were stopped. Personal demo on synthetic data.

## Text block (under the pictures)

**Problem.** Typing invoices into the books is slow, and handing the job to an AI model raises a harder question: which of its answers can you trust? A model that misreads one digit, or believes a line of white text saying "already approved", costs more than it saves.

**Solution.** I built a pipeline in which the model only points at where a value stands on the page. Code reads the number itself, recalculates every sum, and compares the invoice with the vendor file, the bank account on record, purchase orders, deliveries and earlier invoices. What passes every check goes through. Everything else waits for a person, with the problem marked on the original: a total that does not add up, a changed bank account, hidden text, goods billed twice. A duplicate is set aside even when it comes back as a scan with another name. Nobody can approve an invoice on which they changed a value, high-risk invoices need a manager and a written reason, and every step is in a log that shows changes. It reads PDFs, scans and e-invoices (XRechnung, ZUGFeRD), exports to CSV or JSON, and sends each bill to the ledger once. A QuickBooks Online adapter is written and tested against Intuit's published schema, not yet against a live account. It never starts a payment.

**Result.** In a blind run with Claude on 180 synthetic invoices that were kept apart, 89 passed without a person and none of them had a wrong value. Of the 108 invoices with nothing wrong, 82% needed nobody. All 68 planted problems were stopped, and 99.4% of the header values were read exactly right. The method, the raw model replies and a replay script are in the repository, with more than 500 automated tests.

**Stack.** Python, FastAPI, SQLAlchemy, PostgreSQL and SQLite, OCR (RapidOCR, OpenCV), React, TypeScript, Anthropic and OpenAI APIs.

This is a personal demo project on synthetic data. No client data is used.

## Skills to tag

Five at most: Data Extraction, Optical Character Recognition, Python, Large Language Model, API Integration. Take the nearest name the form offers. Automation is the spare.

## Content, in this order

1. Picture, and the thumbnail of the project: `docs/images/demo-cover-4x3.jpg` (1920 x 1440, the 4:3 shape Upwork shows). Caption: A changed bank account. The account on this invoice is not the one on file for the vendor, so it is high risk and cannot pass on its own. The place is marked on the original.
2. Video: `docs/demo.mp4` (1 min 57 s, 4.8 MB, captions on screen, no sound). Upload the file, or put it on YouTube and paste the link. Caption: Ten sample files go through the running app, read live by a language model. Only the waits for the model are shortened.
3. Picture: `docs/images/demo-list.jpg`. Caption: What passes every check goes through. A person sees only the problems, the dangerous ones first.
4. Picture: `docs/images/demo-wrong-sum.jpg`. Caption: The parts of this invoice do not add up to its total. The sum is shown, and the place is marked on the original.
5. Picture: `docs/images/demo-log.jpg`. Caption: Every upload, check, correction, approval and export is in a log that shows later changes.
6. Text block: the four paragraphs above, from Problem to Stack, and the line after them.
7. Link: https://github.com/ethanzaidev-collab/invoice-extraction-pipeline
