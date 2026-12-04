import pytest

from datev_light import buchhaltung as bh
from datev_light.db import verbinden
from datev_light.vorschlag import schlage_vor


@pytest.fixture
def con():
    return verbinden(":memory:")


def beleg(**kw):
    d = dict(belegnr="1", datum="2026-11-03", art="eingang", partner="Büro Schmidt KG",
             beschreibung="Toner", brutto_cent=11900, zahlungsart="offen")
    d.update(kw)
    return bh.BelegEingabe(**d)


@pytest.mark.parametrize("text,erwartet", [
    ("1.234,56", 123456), ("1234,56", 123456), ("1234.56", 123456), ("12", 1200), ("1.000", 100000), ("119 €", 11900),
])
def test_parse_betrag(text, erwartet):
    assert bh.parse_betrag(text) == erwartet


def test_euro():
    assert bh.euro(123456) == "1.234,56 €"
    assert bh.euro(-5) == "-0,05 €"


def test_steuer_aufteilen():
    assert bh.steuer_aufteilen(11900, 19) == (10000, 1900)
    assert bh.steuer_aufteilen(10700, 7) == (10000, 700)
    netto, steuer = bh.steuer_aufteilen(5949, 19)
    assert netto + steuer == 5949 and netto == 4999


def test_vorschlag_telekom_bank():
    v = schlage_vor("eingang", "Telekom Deutschland GmbH", "Mobilfunk", "bank")
    assert (v.soll, v.haben, v.bu) == ("6805", "1800", "9")


def test_vorschlag_gaststaette_ist_bewirtung_nicht_energie():
    v = schlage_vor("eingang", "Gaststätte Zur Linde", "", "kasse")
    assert v.soll == "6640" and v.haben == "1600"


def test_vorschlag_ausgang():
    v = schlage_vor("ausgang", "Müller GmbH", "Beratung", "offen")
    assert (v.soll, v.haben, v.bu) == ("1200", "4400", "3")


def test_vorschlag_unbekannt_niedrige_sicherheit():
    v = schlage_vor("eingang", "Hausmeister Krause", "Sonstiges", "bank")
    assert v.soll == "6300" and v.sicherheit < 50


def test_reverse_charge_hinweis():
    v = schlage_vor("eingang", "Adobe Systems Software Ireland", "Creative Cloud", "bank")
    assert any("13b" in h for h in v.hinweise)


def test_zeilen_vorsteuer():
    z = bh.zeilen_berechnen("6815", "3300", "9", 11900)
    assert [(x.konto, x.soll_cent, x.haben_cent) for x in z] == [
        ("6815", 10000, 0), ("1406", 1900, 0), ("3300", 0, 11900)]


def test_zeilen_umsatzsteuer():
    z = bh.zeilen_berechnen("1200", "4400", "3", 119000)
    assert [(x.konto, x.soll_cent, x.haben_cent) for x in z] == [
        ("1200", 119000, 0), ("4400", 0, 100000), ("3806", 0, 19000)]


def test_zeilen_ohne_steuer_und_fehler():
    assert len(bh.zeilen_berechnen("6400", "1800", "", 5000)) == 2
    with pytest.raises(bh.Fehler):
        bh.zeilen_berechnen("9999", "1800", "", 5000)
    with pytest.raises(bh.Fehler):
        bh.zeilen_berechnen("1800", "1800", "", 5000)


def test_freigabe_schreibt_journal_und_lernt(con):
    bh.beleg_anlegen(con, beleg())
    v = bh.offene_vorschlaege(con)[0]
    # Nutzer korrigiert das Konto auf Bürobedarf -> 6815 war schon so, wir ändern auf 6300
    bh.vorschlag_aendern(con, v["id"], "6300", "3300", "9", "Korrigiert")
    nr = bh.freigeben(con, v["id"])
    con.commit()
    assert nr == 1
    j = bh.journal(con)
    assert sum(z["soll_cent"] for z in j[0]["zeilen"]) == sum(z["haben_cent"] for z in j[0]["zeilen"]) == 11900

    # Zweiter Beleg desselben Partners übernimmt das Gelernte
    bh.beleg_anlegen(con, beleg(belegnr="2"))
    v2 = bh.offene_vorschlaege(con)[0]
    assert v2["soll"] == "6300" and "Gelernt" in v2["begruendung"]

    with pytest.raises(bh.Fehler):
        bh.freigeben(con, v["id"])  # doppelt freigeben geht nicht

    k = bh.kennzahlen(con)
    assert k["vorsteuer"] == 1900 and k["zahllast"] == -1900


def test_ablehnen(con):
    bh.beleg_anlegen(con, beleg())
    vid = bh.offene_vorschlaege(con)[0]["id"]
    bh.ablehnen(con, vid)
    assert bh.offene_vorschlaege(con) == []
    with pytest.raises(bh.Fehler):
        bh.vorschlag_aendern(con, vid, "6300", "3300", "9", "x")


def test_lohnbuchhaltung_ist_buchfuehrung():
    v = schlage_vor("eingang", "Kanzlei Weber Steuerberater", "Lohnbuchhaltung Oktober", "offen")
    assert v.soll == "6830"
