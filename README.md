# HKA Tax

Einfache Buchhaltung für eine GmbH (Kontenrahmen **SKR04**), einfach und übersichtlich.

**Stand: erste Version.** Belege erfassen → Programm schlägt Buchungssatz vor → du prüfst und gibst frei → Buchung steht im Journal.

## Starten

Voraussetzung: Python 3.11 oder neuer.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m hka_tax
```

Der Browser öffnet sich auf http://127.0.0.1:8000. Auf der Übersicht gibt es „Beispielbelege laden“ zum Ausprobieren.
Die Daten liegen in `daten/hka_tax.db` (eine SQLite-Datei), hochgeladene Belege in `daten/belege/`.
Für eine leere Testdatenbank: `HKA_TAX_DB=daten/test.db python -m hka_tax`.

## Was die Version kann

- **Beleg erfassen**: Eingangs- oder Ausgangsrechnung, Bruttobetrag, Bezahlung (offen, Bank, Kasse), optional PDF/Foto.
- **Buchungsvorschlag**: Soll, Haben, Steuerschlüssel und Buchungstext, mit Begründung und Sicherheit.
  - Stichwort-Regeln (Telekom → 6805 Telefon, Aral → 6530 Kfz, Hotel → 6650 mit 7 % …)
  - **Lernt aus Freigaben**: Was du für einen Lieferanten freigibst, wird beim nächsten Beleg vorgeschlagen.
  - Hinweise bei Sonderfällen (Reverse-Charge bei ausländischen Anbietern, Bewirtung 70 %, Miete ohne USt).
- **Prüfen & freigeben**: Konten/Steuer direkt ändern, Vorschau der Buchungszeilen (Netto, Vorsteuer/USt, Brutto), einzeln oder gesammelt freigeben, ablehnen.
- **Bank**: Kontoauszug als CSV (gängige deutsche Banken) oder CAMT.053/XML einlesen, standardmäßig nur der Vormonat.
  - **Ausziffern**: Zahlungen werden offenen Rechnungen zugeordnet (Betrag, Rechnungsnummer im Verwendungszweck, Name) und als Ausgleich vorgeschlagen, z. B. 3300 an 1800.
  - Schon als „per Bank bezahlt“ erfasste Belege werden erkannt und nicht doppelt gebucht.
  - Alle übrigen Umsätze werden als normale Buchung vorgeschlagen (z. B. Kontoführung → 6855).
  - Doppelter Import derselben Datei wird erkannt. Ein Beispiel-Kontoauszug liegt auf der Bank-Seite.
- **Journal**: festgeschriebene Buchungen, CSV-Export.
- **Übersicht**: offene Vorschläge, gebuchte Vor- und Umsatzsteuer, vorläufige Zahllast.

## Annahmen (bitte prüfen)

- Kontenrahmen ist ein **Auszug aus SKR04** (`hka_tax/skr04.py`). Nummern mit der Steuerberatung abgleichen.
- Übliche Steuerschlüssel (BU-Schlüssel): 9 = 19 % VSt, 8 = 7 % VSt, 3 = 19 % USt, 2 = 7 % USt.
- Ist-/Soll-Versteuerung, Reverse-Charge (§ 13b), innergemeinschaftliche Lieferungen und Bewirtungs-Aufteilung werden **noch nicht** automatisch gebucht, nur als Hinweis angezeigt.
- Bankdaten kommen vorerst per Datei-Export aus dem Online-Banking; eine direkte Bankschnittstelle (FinTS/PSD2) folgt später.
- Ausziffern nur bei exakt gleichem Betrag. Teilzahlungen und Skonto werden noch nicht automatisch erkannt.
- Freigegebene Buchungen sind unveränderlich; Storno kommt in einer späteren Version.
- Läuft lokal für eine Person, ohne Login.

## Aufbau

| Datei | Inhalt |
|---|---|
| `hka_tax/skr04.py` | Konten und Steuerschlüssel |
| `hka_tax/vorschlag.py` | Regeln für Buchungsvorschläge |
| `hka_tax/buchhaltung.py` | Fachlogik: Belege, Freigabe, Journalzeilen, Kennzahlen |
| `hka_tax/bank.py` | Kontoauszug einlesen (CSV, CAMT.053), offene Posten, Ausziffern |
| `hka_tax/db.py` | SQLite-Schema |
| `hka_tax/app.py` | Weboberfläche (FastAPI + Jinja) |

Tests: `pip install -r requirements-dev.txt && pytest`

## Nächste Schritte

1. UStVA monatlich/quartalsweise mit Kennzahlen (81, 86, 66 …)
2. Storno, Teilzahlungen/Skonto, Kontenpflege in der Oberfläche
3. Später: Bankschnittstelle, ELSTER, Lexware, Jahresabschluss und Bilanz
