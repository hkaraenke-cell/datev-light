"""Erzeugt die Beispielrechnungen in diesem Ordner (zum Ausprobieren und für die Tests).

Aufruf: pip install reportlab && python tests/beispiele/erzeugen.py
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

HIER = Path(__file__).parent


def rechnung(datei, absender, empfaenger, kopf, positionen, summen, fuss):
    c = canvas.Canvas(str(HIER / datei), pagesize=A4)
    b, h = A4
    y = h - 60
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, absender[0])
    c.setFont("Helvetica", 9)
    for z in absender[1:]:
        y -= 13
        c.drawString(50, y, z)
    y -= 40
    c.setFont("Helvetica", 10)
    for z in empfaenger:
        c.drawString(50, y, z)
        y -= 14
    y -= 20
    for z in kopf:
        c.drawString(330, y, z)
        y -= 14
    y -= 20
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Pos  Bezeichnung")
    c.drawRightString(b - 50, y, "Betrag")
    c.setFont("Helvetica", 10)
    for text, betrag in positionen:
        y -= 16
        c.drawString(50, y, text)
        c.drawRightString(b - 50, y, betrag)
    y -= 30
    for text, betrag in summen:
        c.drawString(330, y, text)
        c.drawRightString(b - 50, y, betrag)
        y -= 16
    y -= 30
    c.setFont("Helvetica", 8)
    for z in fuss:
        c.drawString(50, y, z)
        y -= 11
    c.save()


EMPF = ["Muster Consulting GmbH", "Hannes Beispiel", "Lindenstraße 5", "80331 München"]

rechnung(
    "buerobedarf_schmidt.pdf",
    ["Büro Schmidt KG", "Büro Schmidt KG · Hauptstraße 12 · 10115 Berlin"],
    EMPF,
    ["Rechnungsnummer: 2026-4711", "Rechnungsdatum: 03.11.2026", "Kundennummer: 10023"],
    [("1    Kopierpapier A4, 10 Pakete", "45,00 €"), ("2    Toner HP 305A", "55,00 €")],
    [("Nettobetrag", "100,00 €"), ("zzgl. 19 % USt", "19,00 €"), ("Gesamtbetrag", "119,00 €")],
    ["Zahlbar bis 17.11.2026 ohne Abzug. IBAN DE12 1001 0010 0123 4567 89",
     "USt-IdNr. DE123456789 · Amtsgericht Berlin HRA 12345"],
)

rechnung(
    "hotel_adler.pdf",
    ["Hotel Adler GmbH", "Hotel Adler GmbH · Marktplatz 3 · 60311 Frankfurt"],
    EMPF,
    ["Rechnung Nr. H-5531", "Datum: 10.11.2026"],
    [("1    Übernachtung 10.-11.11.2026 (Messe)", "120,00 €")],
    [("Summe netto", "120,00 €"), ("MwSt 7 %", "8,40 €"), ("Rechnungsbetrag", "128,40 €")],
    ["Betrag dankend erhalten (Kreditkarte).", "USt-IdNr. DE987654321"],
)

rechnung(
    "adobe_reverse_charge.pdf",
    ["Adobe Systems Software Ireland Ltd", "4-6 Riverwalk, Citywest Business Campus, Dublin 24, Ireland"],
    EMPF,
    ["Invoice Number: IE2026-339145", "Invoice Date: Nov 8, 2026"],
    [("1    Creative Cloud All Apps, monthly", "71.39")],
    [("Subtotal", "71.39 EUR"), ("VAT 0 %", "0.00 EUR"), ("Total", "71.39 EUR")],
    ["Reverse charge: VAT to be accounted for by the recipient (Art. 196 VAT Directive).",
     "VAT No. IE6364992H · Paid by credit card"],
)

# "Scan": PDF ohne Textebene (nur eine Fläche)
c = canvas.Canvas(str(HIER / "scan_ohne_text.pdf"), pagesize=A4)
c.setFillGray(0.9)
c.rect(40, 400, 500, 300, fill=1, stroke=0)
c.save()

print("Beispielrechnungen erzeugt in", HIER)
