# Glossar Englisch – Deutsch und Rechtsstand zur E-Rechnung

Die deutschen Texte in diesem Repository (`README.de.md`, `docs/portfolio_entry_de.md`) verwenden die Begriffe aus dieser Tabelle. Quellen und Rechtsstand geprüft am 25. Dezember 2026.

## Begriffe

| Englisch | Deutsch | Hinweis | Quelle |
|---|---|---|---|
| invoice (received) | Rechnung, Eingangsrechnung | „Eingangsrechnung“, wo die Richtung wichtig ist | [Haufe][match-haufe] |
| e-invoice | E-Rechnung | Strukturiertes elektronisches Format. Eine reine PDF-Datei ist eine „sonstige Rechnung“ | [§ 14 Abs. 1 UStG][ustg14] |
| credit note | Rechnungskorrektur (kaufmännische Gutschrift) | Nicht nur „Gutschrift“: Im Umsatzsteuerrecht ist das eine Rechnung, die der Leistungsempfänger ausstellt | [UStAE 14.3, Ausgabe 2024][ustae143], [UStAE 14c.1, Ausgabe 2020/2021][ustae14c] |
| accounts payable | Kreditorenbuchhaltung | | [SAP][ap-sap] |
| vendor | Lieferant | In der Buchhaltung „Kreditor“ | [SAP][vendor-sap] |
| vendor file | Lieferantenstammdaten | SAP: „Kreditorenstammdaten“ | [SAP][vendor-sap] |
| bank account (on file) | (hinterlegte) Bankverbindung | | [SAP][vendor-sap] |
| invoice number | Rechnungsnummer | | [OZG-RE, BT-1][ozgre] |
| due date | Fälligkeitsdatum | | [OZG-RE, BT-9][ozgre] |
| purchase order, order number | Bestellung, Bestellnummer | | [OZG-RE, BT-13][ozgre] |
| tax rate, tax amount | Steuersatz, Steuerbetrag | | [§ 14 Abs. 4 UStG][ustg14] |
| tax number | Steuernummer oder USt-IdNr. | | [§ 14 Abs. 4 UStG][ustg14] |
| to reclaim tax | Vorsteuerabzug | | [Haufe][vorsteuer] |
| goods received, delivery | Wareneingang | | [SAP][ap-sap] |
| three-way matching | Drei-Wege-Abgleich | Bestellung, Wareneingang, Rechnung. Auch „3-Wege-Abgleich“ oder „Three-Way-Match“ | [SAP][match-sap], [Haufe][match-haufe] |
| invoice checking | Rechnungsprüfung | | [SAP][check-sap] |
| ledger account | Sachkonto | | [Haufe][kontierung] |
| choosing the ledger account | Kontierung | | [Haufe][kontierung] |
| advance payment | Anzahlung | | [BMF, 15.10.2026][bmf2026] |
| whoever changed it cannot approve it | Vier-Augen-Prinzip | Hier nur für geänderte Rechnungen | [IHK, Muster-Verfahrensdokumentation][ihk] |
| log | Protokoll | | [GoBD, Abschnitt 8][gobd] |
| statement of account | Kontoauszug des Lieferanten | Nicht der Kontoauszug der Bank | Projekt |
| reminder, quote, order confirmation, delivery note | Mahnung, Angebot, Auftragsbestätigung, Lieferschein | Diese Überschriften erkennt das Programm | `invoicepipe/kinds.py` |
| ledger (as a target) | Buchhaltungssystem | | Projekt |
| ledger entry | Buchung | | Projekt |
| to pass on its own | ohne manuelle Prüfung durchlaufen | Nicht „Dunkelbuchung“: Den Export löst ein Mensch aus | Projekt |
| goes to a person | geht in die manuelle Prüfung | | Projekt |
| to approve | freigeben | | [Haufe][match-haufe] |
| to take back | Freigabe zurücknehmen | Nicht „stornieren“: Es wird nichts gebucht | Projekt |
| header values | Kopfdaten | | Projekt |
| line | Rechnungsposition, Position | | Projekt |
| extractor | Extraktor | Das Modell oder, ohne Modell, die festen Regeln | Projekt |
| known answers | Sollwerte | „Antworten“ sind nur die des Modells | Projekt |
| planted problem | absichtlich eingebautes Problem | | Projekt |
| blind run | Blindtest | | Projekt |
| personal demo project | persönliches Demoprojekt | Nicht „Referenzprojekt“ | Projekt |

„Projekt“ heißt: für diese Texte festgelegt, ohne externe Quelle.

**Nicht verwendet:** „GoBD-konform“, „revisionssicher“, „rechtssicher“. Nichts davon wurde geprüft.

## Rechtsstand zur E-Rechnung in Deutschland

Dies ist eine Zusammenfassung mit Quellen und keine Rechts- oder Steuerberatung.

| Thema | Stand am 25. Dezember 2026 | Amtliche Quelle |
|---|---|---|
| Begriff | Eine E-Rechnung wird in einem strukturierten elektronischen Format ausgestellt, übermittelt und empfangen, das eine elektronische Verarbeitung ermöglicht. | [§ 14 Abs. 1 UStG][ustg14] |
| Pflicht | Für Umsätze zwischen inländischen Unternehmern ist seit dem 1. Januar 2025 regelmäßig eine E-Rechnung auszustellen. Es gelten Übergangsregelungen und Ausnahmen. | [§ 14 Abs. 2 UStG][ustg14], [BMF, Fragen und Antworten][bmffaq] |
| Empfang | Für den Empfang gibt es keine Übergangsregelung. Er muss seit dem 1. Januar 2025 möglich sein. | [BMF, 15.10.2024][bmf2024] |
| Übergang für alle Aussteller | Für Umsätze der Jahre 2025 und 2026 sind bis zum 31. Dezember 2026 Papier und, mit Zustimmung des Empfängers, andere elektronische Formate wie PDF noch zulässig. | [§ 27 Abs. 38 Nr. 1 UStG][ustg27] |
| Übergang für kleinere Aussteller | Dasselbe gilt für Umsätze des Jahres 2027 bis zum 31. Dezember 2027, wenn der Gesamtumsatz des Ausstellers im Vorjahr höchstens 800.000 Euro betrug. | [§ 27 Abs. 38 Nr. 2 UStG][ustg27] |
| Zulässige Formate | Unter anderem XRechnung und ZUGFeRD ab Version 2.0.1, ohne die Profile MINIMUM und BASIC-WL. | [BMF, 15.10.2025][bmf2025] |
| Hybride Rechnung | Weichen Daten und Seitenbild voneinander ab, gehen die strukturierten Daten vor. | [BMF, 15.10.2025][bmf2025] |
| XRechnung | Version 3.0 ist in Kraft und bleibt es mindestens bis zum 31. Juli 2027. Von Version 4.0 ist vorab eine „Vorversion“ veröffentlicht, die noch nicht für den produktiven Einsatz gedacht ist. | [KoSIT, Versionen][kosit], [KoSIT, Version 4.0][kosit4] |
| ZUGFeRD | Version 2.5.2 gilt seit dem 1. September 2026. Version 2.6 wurde am 8. Dezember 2026 veröffentlicht und tritt am 4. Januar 2027 in Kraft. | [FeRD, 2.5.2][ferd252], [FeRD, 2.6][ferd26] |

**Was dieses Projekt davon abdeckt.** Die erzeugten XRechnungen tragen die Kennung der Version 3.0. Die Daten in den PDFs folgen dem Profil EN 16931 und werden in den Tests derzeit gegen das Schema von Factur-X 1.09 geprüft, das zu ZUGFeRD 2.5 gehört. ZUGFeRD 2.6 und XRechnung 4.0 wurden nicht getestet. Weichen Daten und Seitenbild voneinander ab, entscheidet das Programm nicht selbst, welche Angabe gilt: Die Rechnung wird mit hohem Risiko eingestuft und geht in die manuelle Prüfung.

[ustg14]: https://www.gesetze-im-internet.de/ustg_1980/__14.html
[ustg27]: https://www.gesetze-im-internet.de/ustg_1980/__27.html
[ustae143]: https://usth.bundesfinanzministerium.de/usth/2024/A-Umsatzsteuergesetz/IV-Steuer-und-Vorsteuer/Paragraf-14/ae-14-3.html
[ustae14c]: https://usth.bundesfinanzministerium.de/usth/2020-2021/A-Umsatzsteuergesetz/IV-Steuer-und-Vorsteuer/Paragraf-14c/inhalt.html
[bmffaq]: https://www.bundesfinanzministerium.de/Content/DE/FAQ/e-rechnung.html
[bmf2024]: https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2024-10-15-obligatorische-elektronische-rechnung.pdf?__blob=publicationFile
[bmf2025]: https://www.bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2025-10-15-einfuehrung-obligatorische-e-rechnung.pdf?__blob=publicationFile&v=5
[bmf2026]: https://bundesfinanzministerium.de/Content/DE/Downloads/BMF_Schreiben/Steuerarten/Umsatzsteuer/Umsatzsteuer-Anwendungserlass/2026-10-15-obligatorische-elektronische-rechnung.pdf?__blob=publicationFile&v=2
[gobd]: https://ao.bundesfinanzministerium.de/ao/2026/Anhaenge/BMF-Schreiben-und-gleichlautende-Laendererlasse/Anhang-33/anhang-33.html
[ozgre]: https://e-rechnung-bund.de/fileadmin/pdf/Uebersichtsliste-Eingabefelder-OZG-RE_092025.pdf
[kosit]: https://xeinkauf.de/xrechnung/versionen-und-bundles/
[kosit4]: https://xeinkauf.de/xrechnung/version-4/
[ferd252]: https://www.ferd-net.de/en/downloads/publications/details/zugferd-252-deutsch
[ferd26]: https://www.ferd-net.de/aktuelles-veranstaltungen/aktuelles/news/zugferd-26-neues-release-bringt-die-e-rechnung-weiter-voran
[ihk]: https://www.ihk.de/blueprint/servlet/resource/blob/2787208/1a00bfaedfdbbb481eadd33c75e5444d/muster-verfahrensdokumentation-zur-belegablage-data.pdf
[kontierung]: https://www.haufe.de/wissen/finance/richtig-kontieren
[match-haufe]: https://www.haufe.de/finance/steuern-finanzen/kuenstliche-intelligenz-in-finanzabteilungen_190_670028.html
[vorsteuer]: https://www.haufe.de/id/beitrag/deliktische-eingriffe-dritter-bei-der-uebersendung-einer-4-vorsteuerabzug-bei-deliktischem-handeln-eines-dritten-HI17118888.html
[match-sap]: https://learning.sap.com/courses/invoice-reconciliation-de/explaining-the-invoice-reconciliation-process
[ap-sap]: https://learning.sap.com/courses/explaining-payables-invoice-processing-de/den-beschaffungsprozess-erkunden_d7a4061e-3d6a-44ff-bab5-e548bc258dfc_de-DE
[check-sap]: https://learning.sap.com/courses/invoice-verification-in-sap-s-4hana-de/einf-hren-in-die-rechnungspr-fung
[vendor-sap]: https://help.sap.com/docs/SAP_ERP/72b431fb78a649da9c8b46951e64fb88/420cd253913e4608e10000000a174cb4.html?locale=de-DE
