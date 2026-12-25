# Invoice Extraction Pipeline

*Kurzfassung auf Deutsch. Maßgeblich ist das ausführliche englische [README.md](README.md).*

Macht aus Rechnungen als PDF oder Scan geprüfte Buchungen. Jeder Wert verweist auf seine Stelle im Original, jede Summe wird im Code nachgerechnet, und was nicht aufgeht, geht in die manuelle Prüfung.

*Dies ist ein persönliches Demoprojekt mit synthetischen Daten.* Die Unternehmen, Bankverbindungen und Rechnungen sind erfunden und werden von diesem Repository erzeugt.

## Demo

[![Eine Rechnung, deren Bankverbindung nicht die hinterlegte ist: Die Stelle ist im Original markiert, beide Konten stehen nebeneinander](docs/images/demo-changed-account.jpg)](docs/demo.mp4)

**[Demo ansehen (1 min 57 s)](docs/demo.mp4).** Zehn Beispieldateien laufen durch die laufende Anwendung, live gelesen von gpt-6.2-sol über einen ChatGPT-Tarif. Der einzige Schnitt: Die Wartezeiten auf das Modell werden schneller abgespielt. Danach wurde jeder gespeicherte Wert mit den bekannten Antworten verglichen. Das Modell hatte einen Wert falsch, und eine Prüfung hielt diese Rechnung auf. Einzelheiten stehen im [Skript](docs/demo_video_script.md). Bedienoberfläche und Texte im Video sind auf Englisch.

| Was durchläuft und was auf einen Menschen wartet | Eine falsche Summe, im Original markiert | Das Protokoll |
|---|---|---|
| ![Die Liste der wartenden Rechnungen, jede mit ihrem Problem](docs/images/demo-list.jpg) | ![Eine Rechnung, deren Teilbeträge nicht den Gesamtbetrag ergeben](docs/images/demo-wrong-sum.jpg) | ![Das Protokoll der Uploads, Prüfungen, Korrekturen und Exporte](docs/images/demo-log.jpg) |

## Was es tut

- **Liest PDFs, gescannte PDFs, JPG und PNG.** Scans werden gedreht, gerade gerichtet und per OCR auf dem eigenen Rechner gelesen. Dafür verlässt keine Seite den Rechner.
- **Zeigt, woher jeder Wert stammt.** Das Original steht neben den Werten. Zeigen Sie auf einen Wert, wird seine Stelle hervorgehoben.
- **Rechnet alles nach.** Menge mal Preis, die Summe der Positionen, den Steuerbetrag gegen den Steuersatz und den Weg von der Zwischensumme zum Gesamtbetrag.
- **Vergleicht mit dem, was das Unternehmen weiß.** Lieferantenstammdaten, Bankverbindung, frühere Rechnungen, übliche Rechnungshöhe und übliche Form der Rechnungsnummer.
- **Macht den Drei-Wege-Abgleich je Position.** Verglichen wird, was bestellt, geliefert und berechnet wurde, über alle Lieferungen und Rechnungen einer Bestellung.
- **Liest E-Rechnungen ohne Modell.** XRechnung-Dateien sowie ZUGFeRD- oder Factur-X-Daten in einer PDF-Datei. Die Daten werden mit der Seite verglichen, zu der sie gehören. Nennen beide verschiedene Konten oder Beträge, bekommt die Rechnung ein hohes Risiko. Der Rechtsstand zur E-Rechnung steht mit amtlichen Quellen im [Glossar](docs/glossary_de.md#rechtsstand-zur-e-rechnung-in-deutschland).
- **Sortiert aus, was keine Rechnung ist.** Kontoauszüge von Lieferanten, Mahnungen, Angebote, Auftragsbestätigungen und Lieferscheine werden als solche benannt und nie gebucht.
- **Schlägt die Kontierung jeder Position vor.** Grundlage ist, wie Menschen denselben Artikel früher gebucht haben.
- **Entscheidet nach Prüfungen, nicht nach Konfidenzwerten.** Eine Rechnung läuft nur dann ohne manuelle Prüfung durch, wenn jeder Wert auf der Seite gelesen wurde und jede Prüfung stimmt.
- **Lässt Menschen korrigieren und entscheiden.** Jede Korrektur wird protokolliert, und alle Prüfungen laufen erneut. Wer einen Wert geändert hat, kann die Rechnung nicht freigeben (Vier-Augen-Prinzip). Ein hohes Risiko braucht eine Führungskraft und eine schriftliche Begründung.
- **Exportiert jede Rechnung einmal.** Als CSV, als JSON oder an ein Buchhaltungssystem. Ein zweiter Export derselben Rechnung bewirkt nichts.
- **Hat einen Adapter für QuickBooks Online.** Er ist nach dem veröffentlichten Schema von Intuit geschrieben und dagegen getestet. Gegen den echten Dienst lief er nicht.
- **Arbeitet mit Claude, GPT, Ihrem eigenen ChatGPT-Tarif oder ganz ohne Modell.** Ohne Modell greifen feste Regeln für zehn bekannte Layouts, und die Seite weist darauf hin.

Es löst nie eine Zahlung aus. Es endet dort, wo ein Buchhaltungssystem beginnt.

Auf Englisch ausführlicher: [How it works](README.md#how-it-works), [Safety](README.md#safety) und [What is sent to the model](README.md#what-is-sent-to-the-model). Dort steht auch, welche Daten vor dem Senden maskiert werden.

## Ergebnisse

**Blindtest mit 202 zurückgehaltenen Dateien: 89 Rechnungen liefen ohne manuelle Prüfung durch, keine davon mit einem falschen Wert. Jedes absichtlich eingebaute Problem wurde gestoppt.**

| Genau richtig gelesen | Bekanntes Layout, PDF-Text | Bekanntes Layout, Scan | Neues Layout, PDF-Text | Neues Layout, Scan |
|---|---|---|---|---|
| Kopfdaten | 767 / 767 | 427 / 432 | 593 / 596 | 355 / 360 |
| Positionen, alle Werte | 465 / 465 | 208 / 214 | 478 / 478 | 138 / 161 |
| Ganze Rechnung, jeder Wert | 63 / 63 | 32 / 36 | 43 / 46 | 18 / 30 |

- **Verbleibende Arbeit für Menschen:** Von 108 Rechnungen ohne Fehler liefen 89 durch, und 19 gingen in die manuelle Prüfung.
- **Absichtlich eingebaute Probleme:** 68 von 68 gestoppt. Das sind geänderte Bankverbindungen, versteckter Text, falsche Summen, Abweichungen von der Bestellung, Zweitexemplare, verfälschte Textebenen und unsinnig hohe Beträge. Anweisungen, die auf 17 Rechnungen gedruckt waren, änderten nichts.
- **Andere Dateien:** 16 von 16 Kontoauszügen, Angeboten und Ähnlichem wurden erkannt, und 6 von 6 PDFs mit mehreren Rechnungen wurden an den richtigen Seiten getrennt.
- **Kontierung:** 1.289 von 1.318 Positionen bekamen ohne Zutun eines Menschen das richtige Sachkonto, 29 blieben einem Menschen überlassen, und keine war falsch. Die früheren Buchungen sind erfunden und ordentlich. Über ein echtes Unternehmen sagt das deshalb wenig aus.
- **Steuerzeilen** fehlen in der Tabelle, weil sie erst nach deren Veröffentlichung bewertet wurden. Nachträglich aus denselben Antworten bewertet, stimmen sie bei 172 von 175 Rechnungen. Die übrigen drei sind Scans, die in die manuelle Prüfung gingen, und einer davon zählt in der letzten Tabellenzeile als vollständig richtig. Eine Rechnung, die mit einer falschen Steuerzeile durchläuft, zählt jetzt als durchgelaufen mit falschem Wert. Davon gibt es keine.

**Wie gemessen wurde.** Die Dateien sind 180 Rechnungen, 80 davon in vier Layouts, die sonst nirgends vorkommen, und 22 andere Dateien. Das Modell war Claude Sonnet 5.6 am 25. Dezember 2026. Neue Sitzungen bekamen genau den Prompt, den die Anwendung sendet, je zehn Anfragen, und sahen weder Code noch Antworten. Die Testdateien liefen einmal, Code und Prompt standen vorher fest. Davor liefen 40 Entwicklungsdateien auf dieselbe Weise. Danach blieb der Prompt unverändert, geändert wurde das Lesen beschädigter Beträge und Datumsangaben. Kein anderes Modell wurde getestet, und über die bezahlte Schnittstelle können die Ergebnisse abweichen.

**Was schiefging.** Von 13 falschen Werten in den Kopfdaten waren 9 Zeichen, die die OCR falsch gelesen hatte. Vier waren Fehler des Modells: drei Steuernummern, die es übersah, und eine Kundennummer, die es für eine Bestellnummer hielt. Die Prüfungen fingen alle ab. Alle 29 falschen Positionen stehen auf Scans: Bei 11 verlor die OCR den Abstand zwischen zwei Spalten, bei 8 übersah sie das Minuszeichen einer Rechnungskorrektur, bei 7 las sie einen Buchstaben der Beschreibung falsch, und 3 haben andere Ursachen.

**Seitdem geändert.** Sechs der 19 korrekten Rechnungen gingen in die manuelle Prüfung, weil das Programm die erste Zeile einer umbrochenen Kontonummer für ein weiteres Konto hielt. Das und zwei Datumsformen sind behoben. Dieselben Antworten ergeben jetzt 95 statt 89, weiterhin ohne falschen Wert. Die Korrektur entstand aber nach Kenntnis des Ergebnisses, deshalb zählt die 89.

Die Suche nach verstecktem Text wurde nach einem Review erweitert: um blassen Druck, Text über Linien und Wörter, die das Bild der Seite nicht zeigt. Damit erneut gelesen, ergaben die 334 Dateien beider Läufe, 239 ihrer Seiten aus einer Textebene, genau die Wörter, die für den Blindtest gespeichert waren. An den Zahlen oben ändert sich nichts, und keine Seite wurde neu beanstandet.

**Was das nicht zeigt.** Programm, Rechnungen und Antworten stammen vom selben Autor. Echte Rechnungen und echte Scans sind schwieriger. Fünf Rechnungen mit verfälschter Textebene fehlen in der letzten Tabellenzeile, weil das Modell ihren wahren Gesamtbetrag nie zu sehen bekam. Alle fünf wurden gestoppt.

Wie Sie die Zahlen nachstellen, steht im englischen README unter [Results](README.md#results).

## Starten

Python 3.11 oder neuer, dazu Node 22.12 oder neuer, um die Seite zu bauen.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
npm --prefix web ci && npm --prefix web run build
AS_OF_DATE=2026-12-22 python -m invoicepipe serve
```

Öffnen Sie http://127.0.0.1:8230, wählen Sie eine Person und ziehen Sie die Dateien aus `data/samples/` auf die Seite. Ein Schlüssel ist nicht nötig. Was mit jeder Beispieldatei geschieht und wie Sie ein Sprachmodell oder QuickBooks einrichten, steht im englischen README unter [Run it](README.md#run-it).

## Bekannte Grenzen

- **Die OCR kann eines von mehreren gleichen Zeichen verlieren,** wenn der Scan nur Faxqualität hat, etwa „0003889“ als „003889“ lesen, und denselben Fehler zweimal machen. Bei Rechnungsnummern fängt die übliche Nummernform des Lieferanten das meiste davon ab. Eine falsch gelesene Ziffer in einer Rechnungsnummer, die deren Form nicht verändert und zweimal gleich falsch gelesen wird, käme durch.
- **Zwei Fehler, die sich** in jeder betroffenen Summe **aufheben,** findet das Nachrechnen nicht.
- **Eine falsche Beschreibung fällt nicht auf.** Nichts auf einer Rechnung belegt den Wortlaut einer Position. Verweist das Modell dort auf den falschen Text, wird ihm geglaubt. Beträge, Mengen und Preise sind nicht betroffen.
- **Die Scans sind simuliert.** Echte Scanner, Handys und Kaffeeflecken sind schlimmer.
- **Nur gedruckter Text.** Keine Handschrift, und im Testbestand nur englische und deutsche Texte.
- **Die Kontierungsvorschläge kennen nur erfundene Buchungen.** Die Historie in der Demo ist ordentlich. Wie oft ein Vorschlag in einem echten Unternehmen stimmt, hängt davon ab, wie einheitlich dort bisher gebucht wurde.
- **Der Drei-Wege-Abgleich richtet sich nach der Beschreibung.** Die Bestellungen der Demo haben keine Artikelnummern. Benennt ein Lieferant einen Artikel anders als die Bestellung, gibt es eine Rückfrage und keinen Treffer.
- **E-Rechnungen:** Nachlässe auf einzelne Positionen, Preise für Einheiten wie „je 100“, die nicht glatt aufgehen, und Anzahlungen gehen in die manuelle Prüfung. Bestelldaten (Order-X) und andere nationale Formate werden nicht gelesen.
- **Eine PDF-Datei wird nur zwischen Seiten getrennt.** Zwei Rechnungen auf derselben Seite werden nicht getrennt.
- **Die Historie einer Bestellung beginnt mit diesem System,** abgesehen von Mengen, die die Bestellung selbst als bereits berechnet aufführt.
- **Versteckter Text: was weiterhin durchkommt.** Druck mit einem Kontrast von 2 zu 1 oder mehr gegenüber seiner Umgebung gilt als sichtbar. Hellgraues Kleingedrucktes (#aaa auf Weiß) erreicht das Modell also wie jeder andere Text. Wörter mit einem oder zwei Buchstaben werden nicht mit dem Bild verglichen. Folgt das Modell solchem Text, kann es trotzdem keinen Status setzen und keine Zahl liefern, die nicht auf der Seite steht.
- **Versteckter Text: Fehlalarme bei echten Dateien wurden nicht gemessen.** Die Grenzwerte wurden an erzeugten Seiten festgelegt, auf denen keine korrekte Seite beanstandet wird. Nicht ausprobiert wurde eine Schrift, die die OCR nicht lesen kann, etwa eine Barcode-Schrift. So wie die Prüfung arbeitet, würde ihr Text als versteckt gelten und die Rechnung an eine Führungskraft gehen.
- **Der Leseprozess ist begrenzt, nicht isoliert.** Er kennt keine Geheimnisse und hat feste Ressourcengrenzen. Er läuft aber unter demselben Benutzer auf demselben Rechner und ist nicht vom Netzwerk getrennt.
- **Demo-Konten.** Vier erfundene Personen mit einem veröffentlichten Passwort, keine Begrenzung der Anmeldeversuche und eine Sitzung, die zwölf Stunden gilt, auch nach dem Abmelden, falls jemand das Cookie kopiert hat. Der Server ist nur auf diesem Rechner erreichbar. Eine echte Installation braucht die Anmeldung des Unternehmens.
- **Das Protokoll zeigt Änderungen, aber nicht alles.** Wird ein Eintrag geändert oder entfernt, bricht die Kette. Wer in die Datenbank schreiben kann, könnte dennoch die neuesten Einträge abschneiden oder die ganze Kette neu schreiben. Den letzten Hash an anderer Stelle aufzubewahren, würde diese Lücke schließen.
- **Ein einziger Prozess.** Dateien werden von einem Thread im Webserver gelesen. Ein weiterer Serverprozess an derselben Datenbank würde jede Datei noch einmal lesen. Sein Ergebnis wird verworfen, die Arbeit ist vergeudet.
- **Die Liste ist für Hunderte Rechnungen gebaut, nicht für viele Tausend.** Sie zeigt die neuesten 500 und lädt jede davon vollständig. Außerdem liest jede Prüfung die Schlüsselwerte aller früheren Rechnungen, um Dubletten zu finden.
- **Das Zurücknehmen endet dort, wo die Rechnung das System verlassen hat.** Sobald das Buchhaltungssystem oder eine exportierte Datei die Rechnung enthält, lässt sie sich hier weder zurücknehmen noch löschen. Sie muss dort korrigiert werden, wohin sie ging. Ging bei einem Versuch die Antwort verloren, nimmt die Anwendung an, dass das Buchhaltungssystem die Rechnung hat.
- **QuickBooks wurde nicht im echten Betrieb erprobt.** Der Adapter folgt der Schemadatei und den Fehlerbeschreibungen von Intuit und wird durch einen Vertragstest geprüft. Er bucht die Umsatzsteuer als Aufwandszeile. Das passt zu Unternehmen ohne Vorsteuerabzug. Er braucht ein Zugriffstoken, das Sie selbst erneuern. Das Buchhaltungssystem in der Demo ist ein Ersatz, der nur im Arbeitsspeicher besteht.
- **Ein API-Schlüssel wurde nicht im echten Betrieb erprobt.** Die Verbindungen zu Claude und GPT per Schlüssel sind mit Antworten getestet, die nach der Dokumentation der Anbieter geschrieben wurden. Der Blindtest verwendete denselben Prompt, aber in getrennten Sitzungen statt über die bezahlte Schnittstelle.
- **GPT wurde nicht vermessen.** Über einen ChatGPT-Tarif las gpt-6.2-sol die neun Beispieldateien der Demo, die ein Modell brauchen, viermal. Dreimal stimmte jeder Wert. Beim vierten Mal, das im Film zu sehen ist, hielt es die Kundenreferenz auf einem Scan für eine Bestellnummer. Eine solche Bestellung gibt es nicht, deshalb ging die Rechnung in die manuelle Prüfung. Das zeigt, dass die Verbindung funktioniert, nicht wie genau sie bei anderen Rechnungen ist.
- **Eine Kontonummer, die in die nächste Zeile umbricht,** wird nur bis zum Zeilenumbruch maskiert. Was danach kommt, kann gesendet werden.

## Lizenz

MIT
