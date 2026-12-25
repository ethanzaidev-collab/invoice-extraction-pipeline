# Portfolio entry in German

German version of [upwork_portfolio_entry.md](upwork_portfolio_entry.md) for profile pages on project platforms. The figures come from the blind test described in the README. If measurements are taken again, both versions change. The terms follow the [glossary](glossary_de.md).

## Title

Invoice Extraction Pipeline: reading, checking, booking incoming invoices

## Role

AI developer (personal demo project, implemented entirely by myself)

## Description (up to 600 characters)

Invoices come as PDF, scan or e-invoice. An AI model only shows where a value is. Code reads the number itself, recalculates every sum and compares with supplier master data, bank details, orders and earlier invoices. Whatever passes every check goes through. The rest goes to manual review, the problem is marked in the original. Blind test with Claude, 180 synthetic invoices: 89 went through on their own, none with a wrong value. All 68 built-in problems were stopped. Personal demo project with synthetic data.

## Text block

**Problem.** Entering invoices by hand is slow. If an AI model takes over the task, a more difficult question arises: which of its answers can you trust? A model that misreads a digit, or believes a line in white type saying "already approved", costs more than it saves.

**Solution.** I built a pipeline in which the model only points to the place where a value is on the page. Code reads the number itself, recalculates every sum and compares the invoice with supplier master data, bank details on file, orders, goods receipts and earlier invoices. Whatever passes every check goes through. Everything else goes to manual review, and the problem is marked in the original: a total amount that does not add up, changed bank details, hidden text, goods billed twice. A duplicate is sorted out even if it comes back as a scan with a different name. Anyone who has changed a value cannot approve the invoice. Invoices with high risk need a manager and a written justification, and every step is in a log that makes changes visible. The pipeline reads PDFs, scans and e-invoices (XRechnung, ZUGFeRD), exports as CSV or JSON and sends every invoice only once to the accounting system. An adapter for QuickBooks Online is written and tested against Intuit's published schema, but not yet against a real account. It never triggers a payment. [ambiguous: "sie" in the last sentence refers grammatically to the pipeline, not to the adapter; the English "it" does not show this]

**Result.** In a blind test with Claude and 180 held-back synthetic invoices, 89 passed through without manual review, and none of them had a wrong value. Of the 108 invoices without errors, 82% needed no human. [ambiguous: "Rechnungen ohne Fehler" most naturally means invoices that themselves contain no error; it could also mean invoices read without error] All 68 deliberately built-in problems were stopped, and 99.4% of the header data were read exactly right. Method, raw answers of the model and a script for reproducing the results are in the repository, along with more than 500 automated tests.

**Technology.** Python, FastAPI, SQLAlchemy, PostgreSQL and SQLite, OCR (RapidOCR, OpenCV), React, TypeScript, APIs from Anthropic and OpenAI.

This is a personal demo project with synthetic data. No customer data are used.

## Image captions

1. `docs/images/demo-cover-4x3.jpg`: Changed bank details. The account on this invoice is not the supplier's account on file. The invoice is therefore given a high risk and cannot pass through without manual review. The place is marked in the original.
2. `docs/demo.mp4`: Ten sample files run through the running application, read live by a language model. Only the waiting times for the model are shortened.
3. `docs/images/demo-list.jpg`: Whatever passes every check goes through. A human sees only the problems, the dangerous ones first.
4. `docs/images/demo-wrong-sum.jpg`: The partial amounts of this invoice do not add up to the total amount. The invoice is shown, and the place is marked in the original. [ambiguous: "wird gezeigt" can mean that the invoice is shown in this picture or that the application presents it to a human]
5. `docs/images/demo-log.jpg`: Every upload, every check, correction, approval and every export is in a log that makes later changes visible. [ambiguous: "Prüfung" can mean an automatic check or a manual review]

Link: https://github.com/ethanzaidev-collab/invoice-extraction-pipeline
