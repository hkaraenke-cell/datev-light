from hka_tax import bwa
from hka_tax.db import verbinden


def buchen(con, datum, konto, soll=0, haben=0):
    con.execute(
        "INSERT INTO buchungen (buchungsnr, vorschlag_id, datum, belegnr, konto, soll_cent, haben_cent, text) "
        "VALUES (1, 0, ?, 'B', ?, ?, ?, 't')", (datum, konto, soll, haben))


def test_bereiche():
    assert bwa.bereich("4400") == "umsatz"
    assert bwa.bereich("5400") == "material"
    assert bwa.bereich("6310") == "raum"
    assert bwa.bereich("6300") == "sonstige"
    assert bwa.bereich("6815") == "sonstige"
    assert bwa.bereich("6220") == "abschreibung"
    assert bwa.bereich("1800") is None
    assert bwa.bereich("7610") is None  # Ertragsteuern bleiben außen vor


def test_monat_und_jahr():
    con = verbinden(":memory:")
    con.execute("PRAGMA foreign_keys = OFF")
    buchen(con, "2026-10-05", "4400", haben=100_000)
    buchen(con, "2026-11-03", "4400", haben=200_000)
    buchen(con, "2026-11-03", "5400", soll=50_000)
    buchen(con, "2026-11-10", "6310", soll=80_000)
    buchen(con, "2026-11-12", "6815", soll=5_000)
    buchen(con, "2026-11-12", "1406", soll=950)  # Vorsteuer: kein BWA-Posten
    buchen(con, "2025-12-01", "4400", haben=999_999)  # Vorjahr zählt nicht
    buchen(con, "2026-12-01", "4400", haben=777)  # später als gewählter Monat
    b = bwa.berechnen(con, "2026-11")
    z = {x.schluessel: x for x in b.zeilen}
    assert (z["umsatz"].monat, z["umsatz"].jahr) == (200_000, 300_000)
    assert z["rohertrag"].monat == 150_000
    assert z["gesamtkosten"].monat == 85_000
    assert z["ergebnis"].monat == 65_000 and z["ergebnis"].jahr == 165_000
    assert "neutral" not in z
    # Ohne Angabe: letzter Monat mit Buchungen
    assert bwa.berechnen(con).monat == "2026-12"
    assert bwa.anteil(50_000, 200_000) == "25,0 %"
