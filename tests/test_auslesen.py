from pathlib import Path

from fastapi.testclient import TestClient

from hka_tax import buchhaltung as bh
from hka_tax.app import create_app
from hka_tax.auslesen import betrag_zu_cent, rechnung_auslesen, text_aus_datei
from hka_tax.db import verbinden

BEISPIELE = Path(__file__).parent / "beispiele"


def lies(name):
    text, hinweis = text_aus_datei(BEISPIELE / name)
    return rechnung_auslesen(text), hinweis


# ---------- Erkennung aus PDF ----------

def test_buerobedarf_19_prozent():
    e, _ = lies("buerobedarf_schmidt.pdf")
    assert e.datum == "2026-11-03"
    assert e.belegnr == "2026-4711"
    assert e.partner == "Büro Schmidt KG"
    assert (e.brutto_cent, e.netto_cent, e.steuer_cent, e.steuersatz) == (11900, 10000, 1900, 19)
    assert e.ust_id == "DE123456789"
    assert e.zahlungsart == ""  # "Zahlbar bis" -> noch offen
    assert "Kopierpapier" in e.beschreibung


def test_hotel_7_prozent_bezahlt():
    e, _ = lies("hotel_adler.pdf")
    assert (e.datum, e.belegnr, e.brutto_cent, e.steuersatz) == ("2026-11-10", "H-5531", 12840, 7)
    assert e.zahlungsart == "bank"
    assert e.beschreibung.startswith("Übernachtung 10.-11.11.2026")


def test_englische_rechnung_reverse_charge():
    e, _ = lies("adobe_reverse_charge.pdf")
    assert (e.datum, e.belegnr, e.brutto_cent, e.steuersatz) == ("2026-11-08", "IE2026-339145", 7139, 0)
    assert e.partner.startswith("Adobe Systems")
    assert any("Reverse-Charge" in h for h in e.hinweise)


def test_scan_ohne_text_gibt_hinweis():
    e, hinweis = lies("scan_ohne_text.pdf")
    assert e.leer and "eingescannt" in hinweis


# ---------- Erkennung aus Text ----------

def test_bekannter_partner_hat_vorrang():
    text = "Telekom Deutschland GmbH\nRechnung Nr. 55-1\nDatum 02.11.2026\nRechnungsbetrag 59,49 €"
    e = rechnung_auslesen(text, ["Telekom Deutschland GmbH"])
    assert e.partner == "Telekom Deutschland GmbH"
    assert not any("Briefkopf" in h for h in e.hinweise)


def test_eigene_firma_wird_nicht_als_lieferant_genommen():
    text = "Muster Consulting GmbH\nAn: Muster Consulting GmbH\nLieferant: Holz Meier GmbH\nGesamt 50,00"
    e = rechnung_auslesen(text, eigene_firma="Muster Consulting GmbH")
    assert e.partner.endswith("Holz Meier GmbH")


def test_summen_passen_nicht():
    text = "X GmbH\nDatum: 01.11.2026\nNetto 100,00\nUSt 19 % 19,00\nGesamtbetrag 120,00"
    e = rechnung_auslesen(text)
    assert any("ergeben nicht den Gesamtbetrag" in h for h in e.hinweise)


def test_mehrere_steuersaetze():
    text = "Y GmbH\nDatum 05.11.2026\n7 % MwSt 0,70\n19 % MwSt 1,90\nSumme 22,60 €"
    e = rechnung_auslesen(text)
    assert e.steuersatz is None and any("mehrere Steuersätze" in h for h in e.hinweise)


def test_datum_ausgeschrieben_und_faelligkeit_ignoriert():
    text = "Z AG\nFällig am 30.11.2026\nRechnungsdatum: 4. November 2026\nTotal 10,00"
    assert rechnung_auslesen(text).datum == "2026-11-04"


def test_betraege():
    assert betrag_zu_cent("1.234,56") == 123456
    assert betrag_zu_cent("1,234.56") == 123456
    assert betrag_zu_cent("71.39") == 7139
    assert betrag_zu_cent("12,00") == 1200


# ---------- Fachlogik: Steuersatz vom Beleg & Doppelbeleg ----------

def _vorschlag(con):
    return con.execute("SELECT * FROM vorschlaege ORDER BY id DESC LIMIT 1").fetchone()


def test_steuersatz_vom_beleg_korrigiert_vorschlag():
    con = verbinden(":memory:")
    # Stichwort "Hotel" schlägt 7 % vor, auf dem Beleg stehen aber 19 %
    bh.beleg_anlegen(con, bh.BelegEingabe("1", "2026-11-01", "eingang", "Hotel Krone", "Tagungsraum",
                                          11900, "bank", None, 19))
    v = _vorschlag(con)
    assert v["bu"] == "9" and "an den Beleg angepasst" in v["hinweise"]


def test_doppelbeleg_wird_markiert():
    con = verbinden(":memory:")
    b = bh.BelegEingabe("2026-4711", "2026-11-03", "eingang", "Büro Schmidt KG", "Toner", 11900, "offen")
    bh.beleg_anlegen(con, b)
    bh.beleg_anlegen(con, b)
    v = _vorschlag(con)
    assert "Möglicher Doppelbeleg" in v["hinweise"] and v["sicherheit"] <= 20


# ---------- Oberfläche ----------

def _pdf(name):
    return ("dateien", (name, (BEISPIELE / name).read_bytes(), "application/pdf"))


def test_startseite_ist_upload_flaeche(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    seite = c.get("/belege/neu").text
    assert "Belege hier ablegen" in seite and 'name="dateien"' in seite and "multiple" in seite
    assert 'name="partner"' not in seite  # keine Erfassungsmaske auf der Startseite
    assert 'name="partner"' in c.get("/belege/neu?von_hand=1").text


def test_mehrere_belege_direkt_zur_pruefung(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/belege/auslesen", files=[_pdf("hotel_adler.pdf"), _pdf("buerobedarf_schmidt.pdf")])
    assert "2 Beleg(e) ausgelesen" in r.text and "Prüfen" in r.text
    assert "Hotel Adler GmbH" in r.text and "Büro Schmidt KG" in r.text
    assert "6650" in r.text and "6815" in r.text          # Übernachtung / Bürobedarf
    assert "Automatisch vom Beleg gelesen" in r.text and "Belegdaten korrigieren" in r.text
    con = verbinden(tmp_path / "t.db")
    assert sorted(x[0] for x in con.execute("SELECT brutto_cent FROM belege")) == [11900, 12840]
    assert all((tmp_path / "belege" / x[0]).is_file() for x in con.execute("SELECT datei FROM belege"))


def test_unvollstaendiger_beleg_wird_nachgefragt(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/belege/auslesen", files=[_pdf("scan_ohne_text.pdf"), _pdf("hotel_adler.pdf")])
    assert "1 Beleg(e) ausgelesen" in r.text and "Angaben ergänzen" in r.text and "<iframe" in r.text
    name = r.text.split('name="datei_gespeichert" value="')[1].split('"')[0]
    r = c.post("/belege/neu", data=dict(belegnr="S-1", datum="2026-11-20", art="eingang", partner="Druckerei Klein",
                                         beschreibung="Flyer", betrag="238,00", zahlungsart="offen", steuersatz="19",
                                         datei_gespeichert=name))
    assert "Beleg gespeichert" in r.text and "Druckerei Klein" in r.text  # weiter zur Prüfung


def test_beleg_korrigieren_berechnet_vorschlag_neu(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    c.post("/belege/auslesen", files=[_pdf("hotel_adler.pdf")])
    seite = c.get("/belege/1/bearbeiten").text
    assert "Beleg korrigieren" in seite and 'value="128,40"' in seite and "<iframe" in seite
    r = c.post("/belege/1/bearbeiten", data=dict(belegnr="H-5531", datum="2026-11-10", art="eingang",
                                                 partner="Hotel Adler GmbH", beschreibung="Tagungsraum",
                                                 betrag="238,00", zahlungsart="bank", steuersatz="19"))
    assert "Beleg korrigiert" in r.text and "238,00 €" in r.text
    con = verbinden(tmp_path / "t.db")
    v = con.execute("SELECT bu, status FROM vorschlaege").fetchall()
    assert [tuple(x) for x in v] == [("9", "offen")]
    assert "Möglicher Doppelbeleg" not in r.text  # sich selbst nicht als Doppel melden


def test_falscher_dateityp(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/belege/auslesen", files=[("dateien", ("notiz.exe", b"MZ", "application/octet-stream"))])
    assert "PDF oder Foto" in r.text


def test_untergeschobener_dateiname_wird_ignoriert(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/belege/neu", data=dict(datum="2026-11-10", art="eingang", partner="A GmbH", betrag="10",
                                         datei_gespeichert="../../etc/passwd"))
    assert "Beleg gespeichert" in r.text
    con = verbinden(tmp_path / "t.db")
    assert con.execute("SELECT datei FROM belege").fetchone()[0] is None
