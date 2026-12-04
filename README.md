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
- **Journal**: festgeschriebene Buchungen, CSV-Export.
- **Übersicht**: offene Vorschläge, gebuchte Vor- und Umsatzsteuer, vorläufige Zahllast.

## Annahmen (bitte prüfen)

- Kontenrahmen ist ein **Auszug aus SKR04** (`hka_tax/skr04.py`). Nummern mit der Steuerberatung abgleichen.
- Übliche Steuerschlüssel (BU-Schlüssel): 9 = 19 % VSt, 8 = 7 % VSt, 3 = 19 % USt, 2 = 7 % USt.
- Ist-/Soll-Versteuerung, Reverse-Charge (§ 13b), innergemeinschaftliche Lieferungen und Bewirtungs-Aufteilung werden **noch nicht** automatisch gebucht, nur als Hinweis angezeigt.
- Freigegebene Buchungen sind unveränderlich; Storno kommt in einer späteren Version.
- Läuft lokal für eine Person, ohne Login.

## Aufbau

| Datei | Inhalt |
|---|---|
| `hka_tax/skr04.py` | Konten und Steuerschlüssel |
| `hka_tax/vorschlag.py` | Regeln für Buchungsvorschläge |
| `hka_tax/buchhaltung.py` | Fachlogik: Belege, Freigabe, Journalzeilen, Kennzahlen |
| `hka_tax/db.py` | SQLite-Schema |
| `hka_tax/app.py` | Weboberfläche (FastAPI + Jinja) |

Tests: `pip install -r requirements-dev.txt && pytest`

## Nächste Schritte

1. Bankumsätze des Vormonats importieren (CSV/CAMT) und offene Posten ausziffern
2. UStVA monatlich/quartalsweise mit Kennzahlen (81, 86, 66 …)
3. Storno, Kontenpflege in der Oberfläche
4. Später: ELSTER, Lexware, Jahresabschluss und Bilanz
