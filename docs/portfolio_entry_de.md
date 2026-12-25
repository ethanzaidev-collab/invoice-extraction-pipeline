# Portfolio-Eintrag auf Deutsch

Deutsche Fassung von [upwork_portfolio_entry.md](upwork_portfolio_entry.md) für Profilseiten auf Projektplattformen. Die Zahlen stammen aus dem Blindtest, der im README beschrieben ist. Wird neu gemessen, ändern sich beide Fassungen. Die Begriffe folgen dem [Glossar](glossary_de.md).

## Titel

Invoice Extraction Pipeline: Von PDF und Scan zur geprüften Buchung

## Rolle

KI-Entwickler (persönliches Demoprojekt, vollständig selbst umgesetzt)

## Beschreibung (bis 600 Zeichen)

Rechnungen kommen als PDF, Scan oder E-Rechnung. Ein KI-Modell zeigt nur, wo ein Wert steht. Der Code liest die Zahl selbst, rechnet jede Summe nach und vergleicht die Rechnung mit Lieferantenstammdaten, Bankverbindung, Bestellungen und früheren Rechnungen. Was jede Prüfung besteht, läuft durch. Der Rest geht in die manuelle Prüfung, mit Markierung im Original. Blindtest mit Claude, 180 synthetische Rechnungen: 89 liefen ohne manuelle Prüfung durch, keine mit falschem Wert. Alle 68 eingebauten Probleme wurden abgefangen. Persönliches Demoprojekt mit synthetischen Daten.

## Textblock

**Problem.** Rechnungen von Hand zu erfassen, ist zeitaufwendig. Übernimmt ein KI-Modell die Aufgabe, stellt sich eine schwierigere Frage: Welchen seiner Antworten können Sie trauen? Ein Modell, das eine Ziffer falsch liest oder einer Zeile in weißer Schrift mit dem Text „bereits freigegeben“ glaubt, kostet mehr, als es spart.

**Lösung.** Ich habe eine Pipeline gebaut, in der das Modell nur auf die Stelle zeigt, an der ein Wert auf der Seite steht. Der Code liest die Zahl selbst, rechnet jede Summe nach und vergleicht die Rechnung mit Lieferantenstammdaten, hinterlegter Bankverbindung, Bestellungen, Wareneingängen und früheren Rechnungen. Was jede Prüfung besteht, läuft durch. Alles andere geht in die manuelle Prüfung, und das Problem ist im Original markiert: ein Gesamtbetrag, der nicht aufgeht, eine geänderte Bankverbindung, versteckter Text, doppelt berechnete Ware. Eine Dublette wird auch dann aussortiert, wenn sie als Scan mit anderem Namen wiederkommt. Wer einen Wert geändert hat, kann die Rechnung nicht freigeben. Bei hohem Risiko sind die Freigabe durch eine Führungskraft und eine schriftliche Begründung erforderlich, und jeder Schritt steht in einem Protokoll, das Änderungen sichtbar macht. Die Pipeline liest PDFs, Scans und E-Rechnungen (XRechnung, ZUGFeRD), exportiert als CSV oder JSON und sendet jede Rechnung nur einmal an das Buchhaltungssystem. Ein Adapter für QuickBooks Online ist geschrieben und gegen das veröffentlichte Schema von Intuit getestet, aber noch nicht mit einem echten QuickBooks-Konto erprobt. Die Pipeline löst nie eine Zahlung aus.

**Ergebnis.** In einem Blindtest mit Claude und 180 getrennt gehaltenen synthetischen Rechnungen liefen 89 ohne manuelle Prüfung durch, und keine davon hatte einen falschen Wert. Von den 108 einwandfreien Rechnungen liefen 82 % ohne manuelle Prüfung durch. Alle 68 absichtlich eingebauten Probleme wurden abgefangen, und 99,4 % der Kopfdaten wurden exakt gelesen. Methode, Rohantworten des Modells und ein Skript zum Reproduzieren der Ergebnisse liegen im Repository, dazu mehr als 500 automatisierte Tests.

**Technik.** Python, FastAPI, SQLAlchemy, PostgreSQL und SQLite, OCR (RapidOCR, OpenCV), React, TypeScript, APIs von Anthropic und OpenAI.

Dies ist ein persönliches Demoprojekt mit synthetischen Daten. Es werden keine Kundendaten verwendet.

Projektsprache ist Englisch. Schriftliche Unterlagen kann ich auch auf Deutsch liefern.

## Bildunterschriften

1. `docs/images/demo-cover-4x3.jpg`: Eine geänderte Bankverbindung. Das Konto auf dieser Rechnung ist nicht das hinterlegte Konto des Lieferanten. Die Rechnung wird deshalb mit hohem Risiko eingestuft und kann nicht ohne manuelle Prüfung durchlaufen. Die Stelle ist im Original markiert.
2. `docs/demo.de.mp4` (Untertitel auf Deutsch, Bedienoberfläche auf Englisch): Zehn Beispieldateien werden in der laufenden Anwendung verarbeitet, live gelesen von einem Sprachmodell. Nur die Wartezeiten auf das Modell sind verkürzt.
3. `docs/images/demo-list.jpg`: Was jede Prüfung besteht, läuft durch. Ein Mensch sieht nur die Probleme, die gefährlichen zuerst.
4. `docs/images/demo-wrong-sum.jpg`: Die Teilbeträge dieser Rechnung ergeben nicht den Gesamtbetrag. Der Rechenweg wird angezeigt, und die Stelle ist im Original markiert.
5. `docs/images/demo-log.jpg`: Jeder Upload, jede Prüfung, Korrektur, Freigabe und jeder Export steht in einem Protokoll, das spätere Änderungen sichtbar macht.

Link: https://github.com/ethanzaidev-collab/invoice-extraction-pipeline
