# Invoice Extraction Pipeline

*Kurzfassung auf Deutsch. Maßgeblich ist das ausführliche englische [README.md](README.md).*

Macht aus Rechnungen als PDF oder Scan geprüfte Buchungen. Jeder Wert verweist auf seine Stelle im Original, jede Summe wird im Code nachgerechnet, und was nicht aufgeht, geht in die manuelle Prüfung.

*Dies ist ein persönliches Demoprojekt mit synthetischen Daten.* Die Unternehmen, Bankverbindungen und Rechnungen sind erfunden und werden vom Code in diesem Repository erzeugt.

Bei Kundenprojekten ist die Projektsprache Englisch. Schriftliche Unterlagen kann ich auch auf Deutsch liefern.

## Demo

[![Eine Rechnung, deren Bankverbindung nicht die hinterlegte ist: Die Stelle ist im Original markiert, beide Konten stehen nebeneinander](docs/images/demo-changed-account.jpg)](docs/demo.de.mp4)

**[Demo ansehen (1 min 57 s)](docs/demo.de.mp4).** Zehn Beispieldateien werden in der laufenden Anwendung verarbeitet, live gelesen von gpt-6.2-sol über ein ChatGPT-Abonnement. Die einzige Bearbeitung: Die Wartezeiten auf das Modell werden schneller abgespielt. Danach wurde jeder gespeicherte Wert mit den bekannten Sollwerten verglichen. Das Modell gab einen Wert falsch an, und eine Prüfung hielt diese Rechnung auf. Einzelheiten stehen im [Skript](docs/demo_video_script.md). Die Untertitel im Video sind auf Deutsch, die Bedienoberfläche ist auf Englisch. Es gibt auch die [englische Fassung](docs/demo.mp4).

| Was durchläuft und was auf einen Menschen wartet | Eine falsche Summe, im Original markiert | Das Protokoll |
|---|---|---|
| ![Die Liste der wartenden Rechnungen, jede mit ihrem Problem](docs/images/demo-list.jpg) | ![Eine Rechnung, deren Teilbeträge nicht den Gesamtbetrag ergeben](docs/images/demo-wrong-sum.jpg) | ![Das Protokoll der Uploads, Prüfungen, Korrekturen und Exporte](docs/images/demo-log.jpg) |

## Was die Pipeline tut

- **Liest PDFs, gescannte PDFs, JPG und PNG.** Scans werden gedreht, gerade gerichtet und per OCR auf dem eigenen Rechner gelesen. Dafür verlässt keine Seite den Rechner.
- **Zeigt, woher jeder Wert stammt.** Das Original steht neben den Werten. Zeigen Sie auf einen Wert, wird seine Stelle hervorgehoben.
- **Rechnet alles nach.** Menge mal Preis, die Summe der Positionen, den Steuerbetrag anhand des Steuersatzes und die Rechenschritte von der Zwischensumme zum Gesamtbetrag.
- **Vergleicht mit den Daten, die dem Unternehmen vorliegen.** Lieferantenstammdaten, Bankverbindung, frühere Rechnungen, übliche Rechnungshöhe und übliches Format der Rechnungsnummer.
- **Führt den Drei-Wege-Abgleich je Position durch.** Verglichen wird, was bestellt, geliefert und berechnet wurde, über alle Wareneingänge und Rechnungen zu einer Bestellung.
- **Liest E-Rechnungen ohne Modell.** XRechnung-Dateien sowie ZUGFeRD- oder Factur-X-Daten in einer PDF-Datei. Die Daten werden mit dem zugehörigen Seitenbild verglichen. Weichen Konten oder Beträge voneinander ab, wird die Rechnung mit hohem Risiko eingestuft. Der Rechtsstand zur E-Rechnung steht mit amtlichen Quellen im [Glossar](docs/glossary_de.md#rechtsstand-zur-e-rechnung-in-deutschland).
- **Sortiert aus, was keine Rechnung ist.** Kontoauszüge von Lieferanten, Mahnungen, Angebote, Auftragsbestätigungen und Lieferscheine werden als solche benannt und nie gebucht.
- **Schlägt die Kontierung jeder Position vor.** Grundlage ist, wie Menschen denselben Artikel früher gebucht haben.
- **Entscheidet nach Prüfungen, nicht nach Konfidenzwerten.** Eine Rechnung läuft nur dann ohne manuelle Prüfung durch, wenn jeder Wert von der Seite abgelesen wurde und jede Prüfung bestanden ist.
- **Lässt Menschen korrigieren und entscheiden.** Jede Korrektur wird protokolliert, und alle Prüfungen laufen erneut. Wer einen Wert geändert hat, kann die Rechnung nicht freigeben (Vier-Augen-Prinzip). Bei hohem Risiko sind die Freigabe durch eine Führungskraft und eine schriftliche Begründung erforderlich.
- **Exportiert jede Rechnung nur einmal.** Als CSV, als JSON oder an ein Buchhaltungssystem. Ein zweiter Export derselben Rechnung bewirkt nichts.
- **Hat einen Adapter für QuickBooks Online.** Er ist nach dem veröffentlichten Schema von Intuit geschrieben und dagegen getestet. Mit dem echten Dienst wurde er nicht erprobt.
- **Arbeitet mit Claude, GPT, Ihrem eigenen ChatGPT-Abonnement oder ganz ohne Modell.** Ohne Modell greifen feste Regeln für zehn bekannte Layouts, und die Bedienoberfläche weist darauf hin.

Die Pipeline löst nie eine Zahlung aus. Sie endet dort, wo ein Buchhaltungssystem beginnt.

Auf Englisch ausführlicher: [How it works](README.md#how-it-works), [Safety](README.md#safety) und [What is sent to the model](README.md#what-is-sent-to-the-model). Dort steht auch, welche Daten vor dem Senden maskiert werden.

## Ergebnisse

**Blindtest mit 202 getrennt gehaltenen Dateien: 89 Rechnungen liefen ohne manuelle Prüfung durch, keine davon mit einem falschen Wert. Jedes absichtlich eingebaute Problem wurde abgefangen.**

| Exakt gelesen | Bekanntes Layout, PDF-Text | Bekanntes Layout, Scan | Neues Layout, PDF-Text | Neues Layout, Scan |
|---|---|---|---|---|
| Kopfdaten | 767 / 767 | 427 / 432 | 593 / 596 | 355 / 360 |
| Positionen, alle Werte | 465 / 465 | 208 / 214 | 478 / 478 | 138 / 161 |
| Ganze Rechnung, jeder Wert | 63 / 63 | 32 / 36 | 43 / 46 | 18 / 30 |

- **Verbleibender manueller Aufwand:** Von 108 einwandfreien Rechnungen liefen 89 durch, und 19 gingen in die manuelle Prüfung.
- **Absichtlich eingebaute Probleme:** 68 von 68 abgefangen. Das sind geänderte Bankverbindungen, versteckter Text, falsche Summen, Abweichungen von der Bestellung, Dubletten, verfälschte Textebenen und unsinnige Beträge. Anweisungen, die auf 17 Rechnungen gedruckt waren, änderten nichts.
- **Andere Dateien:** 16 von 16 Kontoauszügen, Angeboten und Ähnlichem wurden erkannt, und 6 von 6 PDFs mit mehreren Rechnungen wurden an den richtigen Seiten getrennt.
- **Kontierung:** 1.289 von 1.318 Positionen bekamen ohne Zutun eines Menschen das richtige Sachkonto, 29 blieben einem Menschen überlassen, und keine war falsch. Die früheren Buchungen sind erfunden und einheitlich. Über ein echtes Unternehmen sagt das deshalb wenig aus.
- **Steuerzeilen** fehlen in der Tabelle, weil sie erst nach deren Veröffentlichung bewertet wurden. Nachträglich aus denselben Antworten des Modells bewertet, stimmen sie bei 172 von 175 Rechnungen. Die übrigen drei sind Scans, die in die manuelle Prüfung gingen, und einer davon zählt in der letzten Tabellenzeile als vollständig richtig. Eine Rechnung, die mit einer falschen Steuerzeile durchläuft, zählt jetzt als durchgelaufen mit falschem Wert. Davon gibt es keine.

**Wie gemessen wurde.** Die Dateien sind 180 Rechnungen, 80 davon in vier Layouts, die sonst nirgends vorkommen, und 22 andere Dateien. Verwendet wurde Claude Sonnet 5.6, am 25. Dezember 2026. Neue Sitzungen mit je zehn Anfragen bekamen genau den Prompt, den die Anwendung sendet, und sahen weder Code noch Sollwerte. Die Testdateien wurden einmal verarbeitet, Code und Prompt standen vorher fest. Davor wurden 40 Entwicklungsdateien auf dieselbe Weise verarbeitet. Nach diesen Entwicklungsdateien blieb der Prompt unverändert, geändert wurde das Lesen beschädigter Beträge und Datumsangaben. Kein anderes Modell wurde getestet, und über die kostenpflichtige API können die Ergebnisse abweichen.

**Was schiefging.** Von 13 falschen Werten in den Kopfdaten gingen 9 auf Zeichen zurück, die die OCR falsch gelesen hatte. Vier waren Fehler des Modells: drei Steuernummern, die es übersah, und eine Kundennummer, die es für eine Bestellnummer hielt. Die Prüfungen fingen sie alle ab. Alle 29 falschen Positionen stehen auf Scans: Bei 11 verlor die OCR den Abstand zwischen zwei Spalten, bei 8 übersah sie das Minuszeichen einer Rechnungskorrektur, bei 7 las sie einen Buchstaben der Beschreibung falsch, und 3 haben andere Ursachen.

**Seitdem geändert.** Sechs der 19 korrekten Rechnungen in der manuellen Prüfung waren dort, weil das Programm die erste Zeile einer umbrochenen Kontonummer für ein zweites Konto hielt. Dieser Fehler und die Fehler bei zwei Datumsformaten sind behoben. Dieselben Antworten des Modells ergeben jetzt 95 statt 89, weiterhin ohne falschen Wert. Die Korrektur entstand aber nach Kenntnis des Ergebnisses, deshalb zählt die 89.

Die Suche nach verstecktem Text wurde nach einem Review um blassen Druck, um Text über Linien und um Wörter erweitert, die das Bild der Seite nicht zeigt. Die 334 Dateien beider Läufe wurden damit erneut gelesen, 239 ihrer Seiten aus einer Textebene. Das ergab genau die Wörter, die für den Blindtest gespeichert waren. An den Zahlen oben ändert sich nichts, und keine Seite wurde neu beanstandet.

**Was das nicht zeigt.** Programm, Rechnungen und Sollwerte stammen vom selben Autor. Echte Rechnungen und echte Scans sind schwieriger. Fünf Rechnungen mit verfälschter Textebene fehlen in der letzten Tabellenzeile, weil das Modell ihren wahren Gesamtbetrag nie zu sehen bekam. Alle fünf wurden gestoppt.

Wie Sie die Zahlen reproduzieren, steht im englischen README unter [Results](README.md#results).

## Starten

Python 3.11 oder neuer, dazu Node 22.12 oder neuer, um die Bedienoberfläche zu bauen.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
npm --prefix web ci && npm --prefix web run build
AS_OF_DATE=2026-12-22 python -m invoicepipe serve
```

Öffnen Sie http://127.0.0.1:8230, wählen Sie eine Person und ziehen Sie die Dateien aus `data/samples/` in die Bedienoberfläche. Ein API-Schlüssel ist nicht nötig. Was mit jeder Beispieldatei geschieht und wie Sie ein Sprachmodell oder QuickBooks einrichten, steht im englischen README unter [Run it](README.md#run-it).

## Bekannte Grenzen

- **Die OCR kann eines von mehreren gleichen Zeichen verlieren,** wenn der Scan nur Faxqualität hat. Sie kann dann etwa „0003889“ als „003889“ lesen und denselben Fehler zweimal machen. Bei Rechnungsnummern fängt das übliche Nummernformat des Lieferanten das meiste davon ab. Eine falsch gelesene Ziffer in einer Rechnungsnummer, die deren Format nicht verändert und zweimal gleich falsch gelesen wird, käme durch.
- **Zwei Fehler, die sich** in jeder betroffenen Summe **aufheben,** findet das Nachrechnen nicht.
- **Eine falsche Beschreibung fällt nicht auf.** Nichts auf einer Rechnung belegt den Wortlaut einer Position. Verweist der Extraktor (das Modell oder die festen Regeln) dort auf den falschen Text, wird dieser übernommen. Beträge, Mengen und Preise sind nicht betroffen.
- **Die Scans sind simuliert.** Echte Scans, Handyfotos und Seiten mit Kaffeeflecken sind schwieriger zu lesen.
- **Nur gedruckter Text.** Keine Handschrift, und im Testbestand nur englische und deutsche Texte.
- **Die Kontierungsvorschläge beruhen nur auf erfundenen Buchungen.** Die Historie in der Demo ist einheitlich. Wie oft ein Vorschlag in einem echten Unternehmen stimmt, hängt davon ab, wie einheitlich dort bisher gebucht wurde.
- **Der Drei-Wege-Abgleich richtet sich nach der Beschreibung.** Die Bestellungen der Demo haben keine Artikelnummern. Benennt ein Lieferant einen Artikel anders als die Bestellung, gibt es eine Rückfrage und keinen Treffer.
- **E-Rechnungen:** Rechnungen mit Nachlässen auf einzelne Positionen, mit Preisen je Preiseinheit (etwa „je 100“), die nicht glatt aufgehen, oder mit Anzahlungen gehen in die manuelle Prüfung. Bestelldaten (Order-X) und andere nationale Formate werden nicht gelesen.
- **Eine PDF-Datei wird nur zwischen Seiten getrennt.** Zwei Rechnungen auf derselben Seite werden nicht getrennt.
- **Die Historie einer Bestellung beginnt mit diesem System,** abgesehen von Mengen, die die Bestellung selbst als bereits berechnet aufführt.
- **Versteckter Text: was weiterhin durchkommt.** Druck mit einem Kontrast von 2 zu 1 oder mehr gegenüber seiner Umgebung gilt als sichtbar. Hellgraues Kleingedrucktes (#aaa auf Weiß) erreicht den Extraktor also wie jeder andere Text. Wörter mit einem oder zwei Buchstaben werden nicht mit dem Bild verglichen. Folgt ein Extraktor solchem Text, kann er trotzdem keinen Status setzen und keine Zahl liefern, die nicht auf der Seite steht.
- **Versteckter Text: Fehlalarme bei echten Dateien wurden nicht gemessen.** Die Grenzwerte wurden an erzeugten Seiten festgelegt, von denen keine korrekte beanstandet wird. Nicht ausprobiert wurde eine Schrift, die die OCR nicht lesen kann, etwa eine Barcode-Schrift. So wie die Prüfung arbeitet, würde ihr Text als versteckt gelten und die Rechnung an eine Führungskraft gehen.
- **Der Leseprozess ist begrenzt, nicht isoliert.** Ihm werden keine Schlüssel oder Passwörter übergeben, und er hat feste Ressourcengrenzen. Er läuft aber unter demselben Benutzer auf demselben Rechner und ist nicht vom Netzwerk getrennt.
- **Demo-Konten.** Vier erfundene Personen mit einem veröffentlichten Passwort, keine Begrenzung der Anmeldeversuche und eine Sitzung, die zwölf Stunden gilt, auch nach dem Abmelden, falls jemand das Cookie kopiert hat. Der Server ist nur von dem Rechner aus erreichbar, auf dem er läuft. Eine echte Installation braucht das Anmeldesystem des Unternehmens.
- **Das Protokoll zeigt Änderungen, aber nicht alles.** Wird ein Eintrag geändert oder entfernt, bricht die Kette. Wer in die Datenbank schreiben kann, könnte dennoch die neuesten Einträge abschneiden oder die ganze Kette neu schreiben. Den letzten Hash an anderer Stelle aufzubewahren, würde diese Lücke schließen.
- **Ein einziger Prozess.** Dateien werden von einem Thread im Webserver gelesen. Ein zweiter Serverprozess an derselben Datenbank würde jede Datei noch einmal lesen. Sein Ergebnis würde verworfen, die Arbeit wäre vergeudet.
- **Die Liste ist für Hunderte Rechnungen gebaut, nicht für viele Tausend.** Sie zeigt die neuesten 500 und lädt jede davon vollständig. Außerdem liest jede Prüfung die Schlüsselwerte aller früheren Rechnungen, um Dubletten zu finden.
- **Die Freigabe lässt sich nicht mehr zurücknehmen, wenn die Rechnung das System verlassen hat.** Sobald das Buchhaltungssystem oder eine exportierte Datei die Rechnung enthält, lässt sich hier weder die Freigabe zurücknehmen noch die Rechnung löschen. Sie muss dort korrigiert werden, wohin sie exportiert wurde. Ging bei einem Versuch die Antwort verloren, nimmt die Anwendung an, dass das Buchhaltungssystem die Rechnung hat.
- **QuickBooks wurde nicht im echten Betrieb erprobt.** Der Adapter folgt der Schemadatei und den Fehlerbeschreibungen von Intuit und wird durch einen Contract-Test geprüft. Er bucht die Umsatzsteuer in einer eigenen Zeile als Aufwand. Das passt zu Unternehmen ohne Vorsteuerabzug. Er braucht ein Zugriffstoken, das Sie selbst erneuern. Das Buchhaltungssystem in der Demo ist ein Ersatz (Mock), der nur im Arbeitsspeicher existiert.
- **Der Zugang per API-Schlüssel wurde nicht im echten Betrieb erprobt.** Die Verbindungen zu Claude und GPT per Schlüssel sind mit Antworten getestet, die nach der Dokumentation der Anbieter geschrieben wurden. Der Blindtest verwendete denselben Prompt, aber in getrennten Sitzungen statt über die kostenpflichtige API.
- **Die Genauigkeit von GPT wurde nicht gemessen.** Über ein ChatGPT-Abonnement las gpt-6.2-sol die neun Beispieldateien der Demo, die ein Modell brauchen, viermal. Dreimal stimmte jeder Wert. Beim vierten Mal, das im Video zu sehen ist, hielt es die Kundenreferenz auf einem Scan für eine Bestellnummer. Eine solche Bestellung gibt es nicht, deshalb ging die Rechnung in die manuelle Prüfung. Das zeigt, dass die Verbindung funktioniert, aber nicht, wie genau das Modell bei anderen Rechnungen ist.
- **Eine Kontonummer, die in die nächste Zeile umbricht,** wird nur bis zum Zeilenumbruch maskiert. Was danach kommt, kann gesendet werden.

## Lizenz

MIT
