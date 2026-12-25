# Portfolio-Eintrag auf Deutsch

Deutsche Fassung von [upwork_portfolio_entry.md](upwork_portfolio_entry.md) für Profilseiten auf Projektplattformen. Die Zahlen stammen aus dem Blindtest, der im README beschrieben ist. Wird neu gemessen, ändern sich beide Fassungen. Die Begriffe folgen dem [Glossar](glossary_de.md).

## Titel

Invoice Extraction Pipeline: Eingangsrechnungen lesen, prüfen, buchen

## Rolle

KI-Entwickler (persönliches Demoprojekt, vollständig selbst umgesetzt)

## Beschreibung (bis 600 Zeichen)

Rechnungen kommen als PDF, Scan oder E-Rechnung. Ein KI-Modell zeigt nur, wo ein Wert steht. Code liest die Zahl selbst, rechnet jede Summe nach und vergleicht mit Lieferantenstammdaten, Bankverbindung, Bestellungen und früheren Rechnungen. Was jede Prüfung besteht, läuft durch. Der Rest geht in die manuelle Prüfung, das Problem ist im Original markiert. Blindtest mit Claude, 180 synthetische Rechnungen: 89 liefen allein durch, keine mit falschem Wert. Alle 68 eingebauten Probleme wurden gestoppt. Persönliches Demoprojekt mit synthetischen Daten.

## Textblock

**Problem.** Rechnungen von Hand zu erfassen ist langsam. Übernimmt ein KI-Modell die Aufgabe, stellt sich eine schwierigere Frage: Welchen seiner Antworten können Sie trauen? Ein Modell, das eine Ziffer falsch liest oder einer Zeile in weißer Schrift mit „bereits freigegeben“ glaubt, kostet mehr, als es spart.

**Lösung.** Ich habe eine Pipeline gebaut, in der das Modell nur auf die Stelle zeigt, an der ein Wert auf der Seite steht. Code liest die Zahl selbst, rechnet jede Summe nach und vergleicht die Rechnung mit Lieferantenstammdaten, hinterlegter Bankverbindung, Bestellungen, Wareneingängen und früheren Rechnungen. Was jede Prüfung besteht, läuft durch. Alles andere geht in die manuelle Prüfung, und das Problem ist im Original markiert: ein Gesamtbetrag, der nicht aufgeht, eine geänderte Bankverbindung, versteckter Text, doppelt berechnete Ware. Eine Dublette wird auch dann aussortiert, wenn sie als Scan mit anderem Namen wiederkommt. Wer einen Wert geändert hat, kann die Rechnung nicht freigeben. Rechnungen mit hohem Risiko brauchen eine Führungskraft und eine schriftliche Begründung, und jeder Schritt steht in einem Protokoll, das Änderungen sichtbar macht. Die Pipeline liest PDFs, Scans und E-Rechnungen (XRechnung, ZUGFeRD), exportiert als CSV oder JSON und sendet jede Rechnung nur einmal an das Buchhaltungssystem. Ein Adapter für QuickBooks Online ist geschrieben und gegen das veröffentlichte Schema von Intuit getestet, aber noch nicht gegen ein echtes Konto. Eine Zahlung löst sie nie aus.

**Ergebnis.** In einem Blindtest mit Claude und 180 zurückgehaltenen synthetischen Rechnungen liefen 89 ohne manuelle Prüfung durch, und keine davon hatte einen falschen Wert. Von den 108 Rechnungen ohne Fehler brauchten 82 % keinen Menschen. Alle 68 absichtlich eingebauten Probleme wurden gestoppt, und 99,4 % der Kopfdaten wurden genau richtig gelesen. Methode, Rohantworten des Modells und ein Skript zum Nachstellen liegen im Repository, dazu mehr als 500 automatisierte Tests.

**Technik.** Python, FastAPI, SQLAlchemy, PostgreSQL und SQLite, OCR (RapidOCR, OpenCV), React, TypeScript, APIs von Anthropic und OpenAI.

Dies ist ein persönliches Demoprojekt mit synthetischen Daten. Es werden keine Kundendaten verwendet.

## Bildunterschriften

1. `docs/images/demo-cover-4x3.jpg`: Eine geänderte Bankverbindung. Das Konto auf dieser Rechnung ist nicht das hinterlegte Konto des Lieferanten. Die Rechnung bekommt deshalb ein hohes Risiko und kann nicht ohne manuelle Prüfung durchlaufen. Die Stelle ist im Original markiert.
2. `docs/demo.mp4`: Zehn Beispieldateien laufen durch die laufende Anwendung, live gelesen von einem Sprachmodell. Nur die Wartezeiten auf das Modell sind verkürzt.
3. `docs/images/demo-list.jpg`: Was jede Prüfung besteht, läuft durch. Ein Mensch sieht nur die Probleme, die gefährlichen zuerst.
4. `docs/images/demo-wrong-sum.jpg`: Die Teilbeträge dieser Rechnung ergeben nicht den Gesamtbetrag. Die Rechnung wird gezeigt, und die Stelle ist im Original markiert.
5. `docs/images/demo-log.jpg`: Jeder Upload, jede Prüfung, Korrektur, Freigabe und jeder Export steht in einem Protokoll, das spätere Änderungen sichtbar macht.

Link: https://github.com/ethanzaidev-collab/invoice-extraction-pipeline
