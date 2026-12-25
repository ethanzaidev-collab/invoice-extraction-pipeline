# Bildunterschriften im Demo-Video

1. **Invoice Extraction Pipeline**: Aus PDFs und Scans werden geprüfte Buchungen
2. Rechnungen hineinziehen, auch schiefe Scans
3. Ein Sprachmodell zeigt, wo jeder Wert steht. **Der Code liest die Zahl** von der Seite und prüft sie
4. Was jede Prüfung besteht, läuft durch. **Ein Mensch sieht nur die Probleme**, die gefährlichen zuerst
5. Die Summe geht nicht auf. Der Rechenweg wird angezeigt, **die Stelle ist im Original markiert**
6. Zeigen Sie auf einen Wert, um zu sehen, **wo er gelesen wurde**
7. Der Prüfer korrigiert den Gesamtbetrag. Alle Prüfungen laufen erneut
8. Wer einen Wert geändert hat, **kann die Rechnung nicht freigeben**. Das muss eine andere Person tun
9. Die Bankverbindung ist nicht die des Lieferanten. **Das läuft nie ohne manuelle Prüfung durch**, auch wenn alles andere stimmt
10. Weißer Text in der Datei behauptet, die Rechnung sei schon freigegeben. **Das Modell bekommt ihn nie zu sehen**
11. Bestellung, Wareneingang und Rechnung werden **je Position** verglichen: Beide Artikel wurden schon vollständig berechnet
12. Dieselbe Rechnung kommt noch einmal, als Scan mit anderem Namen
13. Sie wird als **Dublette** erkannt und nie doppelt gebucht
14. Die Führungskraft gibt die korrigierte Rechnung frei
15. Solange eine Rechnung nicht an das Buchhaltungssystem ging, kann eine Führungskraft die **Freigabe zurücknehmen**, mit Begründung
16. Export an das Buchhaltungssystem, hier ein Ersatz, oder als CSV-Datei
17. Ein zweiter Klick sendet nichts doppelt
18. Jeder Schritt steht im Protokoll: wer, was, alter und neuer Wert. **Ein geänderter Eintrag bricht die Kette**
19. Einmal gemessen mit Claude Sonnet 5.6, 180 neue synthetische Rechnungen: **89 liefen ohne Eingriff durch, keine mit falschem Wert**

# Schlusstafel im Demo-Video

Invoice Extraction Pipeline

Das Modell zeigt die Stelle. Der Code liest, prüft und entscheidet, wer nachsehen muss.

Jeder Wert verweist auf seine Stelle im Original

Falsche Summen, geänderte Konten und versteckter Text gehen in die manuelle Prüfung, Dubletten werden aussortiert

Zwei Personen bei jeder geänderten Rechnung und ein Protokoll über jeden Schritt

Die Pipeline löst nie eine Zahlung aus

github.com/ethanzaidev-collab/invoice-extraction-pipeline

Ein persönliches Demoprojekt. Alle Unternehmen, Konten und Rechnungen sind erfunden.

Live aufgenommen mit gpt-6.2-sol über ein ChatGPT-Abonnement. Wartezeiten sind verkürzt. Die deutschen Texte wurden nachträglich eingesetzt.

# Einzelne Sätze aus dem README und dem Portfolio-Eintrag

- Projektsprache ist Englisch. Schriftliche Unterlagen kann ich auch auf Deutsch liefern.
- Die Texte im Videobalken sind auf Deutsch, die Bedienoberfläche ist auf Englisch.
