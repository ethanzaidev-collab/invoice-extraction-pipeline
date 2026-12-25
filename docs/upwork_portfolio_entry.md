# Upwork portfolio entry

The figures come from the blind run described in the README. Change them if the evaluation is run again.

## Title

Invoice Extraction Pipeline: PDFs and Scans to Checked Ledger Entries

## Your role

AI Developer (personal demo project, built end to end)

## Description

**Problem.** Typing invoices into the books is slow, and handing the job to an AI model raises a harder question: which of its answers can you trust? A model that misreads one digit, or believes a line of white text saying "already approved", costs more than it saves.

**Solution.** I built a pipeline in which the model only points at where a value stands on the page. Code reads the number itself, recalculates every sum, and compares the invoice with the vendor file, the bank account on record, purchase orders, deliveries and earlier invoices. What passes every check goes through. Everything else waits for a person, with the problem marked on the original: a total that does not add up, a changed bank account, hidden text, goods billed twice. A duplicate is set aside even when it comes back as a scan with another name. Nobody can approve an invoice on which they changed a value, high-risk invoices need a manager and a written reason, and every step is in a log that shows changes. It reads PDFs, scans and e-invoices (XRechnung, ZUGFeRD), exports to CSV or JSON, and sends each bill to the ledger once. A QuickBooks Online adapter is written and tested against Intuit's published schema, not yet against a live account. It never starts a payment.

**Result.** In a blind run with Claude on 180 synthetic invoices that were kept apart, 89 passed without a person and none of them had a wrong value. Of the 108 invoices with nothing wrong, 82% needed nobody. All 68 planted problems were stopped, and 99.4% of the header values were read exactly right. The method, the raw model replies and a replay script are in the repository, with more than 500 automated tests.

**Stack.** Python, FastAPI, SQLAlchemy, PostgreSQL and SQLite, OCR (RapidOCR, OpenCV), React, TypeScript, Anthropic and OpenAI APIs.

This is a personal demo project on synthetic data. No client data is used.

## Skills to tag

Data Extraction, OCR, Python, Large Language Model, API Integration, Automation

## Attachments

1. Cover image: `docs/images/demo-changed-account.jpg` (a changed bank account, marked on the invoice).
2. Demo video: `docs/demo.mp4` (1 min 57 s, captions on screen, no sound). Upload the file, or put it on YouTube and paste the link.
3. More images if the form allows: `demo-list.jpg`, `demo-wrong-sum.jpg`, `demo-log.jpg` in `docs/images/`.
4. Link to the GitHub repository.
