# Captions in the demo video

1. **Invoice Extraction Pipeline**: PDFs and scans become checked accounting entries [ambiguous: "Buchungen" could also be "postings" or "bookings"]
2. Drag invoices in, even crooked scans
3. A language model shows where each value is located. **The code reads the number** from the page and checks it
4. Whatever passes every check goes through. **A human sees only the problems**, the dangerous ones first
5. The total does not add up. The calculation is displayed, **the place is marked in the original** [ambiguous: "die Stelle" does not say which place; most naturally the place of the total or error on the invoice]
6. Point to a value to see **where it was read**
7. The reviewer corrects the total amount. All checks run again
8. Anyone who has changed a value **cannot approve the invoice**. Another person must do that
9. The bank details are not those of the supplier. **This never goes through without a manual check**, even if everything else is correct
10. White text in the file claims that the invoice has already been approved. **The model never gets to see it** [ambiguous: "ihn" refers grammatically to the text, not the invoice or the file]
11. Purchase order, goods receipt and invoice are compared **per line item**: both items have already been fully invoiced [ambiguous: "berechnet" could also mean "calculated"; "invoiced/charged" is the natural reading here]
12. The same invoice comes in once more, as a scan with a different name
13. It is recognised as a **duplicate** and never posted twice
14. The manager approves the corrected invoice
15. As long as an invoice has not gone to the accounting system, a manager can **withdraw the approval**, with a statement of reasons [ambiguous: "mit Begründung" does not say whether giving reasons is mandatory; most naturally it is part of the procedure]
16. Export to the accounting system, here a stand-in, or as a CSV file [ambiguous: "hier ein Ersatz" most naturally means that the accounting system shown is a stand-in, but could refer to the export]
17. A second click sends nothing twice
18. Every step is in the log: who, what, old and new value. **A changed entry breaks the chain**
19. Measured once with Claude Sonnet 5.6, 180 new synthetic invoices: **89 went through without intervention, none with a wrong value** [ambiguous: "keine" most naturally means none of the 89, but could be read as none of the 180] [ambiguous: "neue" could mean newly created or not previously used]

# End card in the demo video

Invoice Extraction Pipeline

The model shows the place. The code reads, checks and decides who has to take a look. [ambiguous: "wer nachsehen muss" literally means which person has to look; it could loosely mean whether someone has to look]

Every value points to its place in the original

Wrong totals, changed accounts and hidden text go to manual review, duplicates are sorted out [ambiguous: "Konten" most naturally means bank accounts here, but could mean ledger accounts] [ambiguous: "aussortiert" means weeded out / set aside; it does not say whether they are deleted or kept]

Two people for every changed invoice and a log of every step [ambiguous: "geänderten" most naturally means changed by a reviewer in the system, but could mean an invoice altered by someone else]

The pipeline never triggers a payment

github.com/ethanzaidev-collab/invoice-extraction-pipeline

A personal demo project. All companies, accounts and invoices are fictitious.

Recorded live with gpt-6.2-sol via a ChatGPT subscription. Waiting times are shortened. The German texts were inserted afterwards.

# Single sentences from the README and the portfolio entry

- The project language is English. I can also deliver written documents in German. [ambiguous: "auch auf Deutsch" could mean in German in addition to English, or in German instead if wanted]
- The texts in the video bar are in German, the user interface is in English. [ambiguous: "Videobalken" is not a standard term; most naturally the caption bar shown in the video]
