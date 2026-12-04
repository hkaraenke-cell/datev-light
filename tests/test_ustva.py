from datetime import date

import pytest
from fastapi.testclient import TestClient

from hka_tax import buchhaltung as bh
from hka_tax import ustva
from hka_tax.app import create_app
from hka_tax.db import verbinden


def _buche(con, datum, art, partner, brutto, bu, soll, haben, freigeben=True):
    bid = bh.beleg_anlegen(con, bh.BelegEingabe("1", datum, art, partner, "", brutto, "offen"))
    vid = con.execute("SELECT id FROM vorschlaege WHERE beleg_id=?", (bid,)).fetchone()[0]
    bh.vorschlag_aendern(con, vid, soll, haben, bu, partner)
    if freigeben:
        bh.freigeben(con, vid)
    con.commit()


def test_zeitraeume():
    assert ustva.zeitraum_aus("monat", None, None, date(2026, 1, 15)) == ustva.Zeitraum("monat", 2025, 12)
    assert ustva.zeitraum_aus("quartal", None, None, date(2026, 12, 4)) == ustva.Zeitraum("quartal", 2026, 3)
    q4 = ustva.Zeitraum("quartal", 2026, 4)
    assert (q4.von, q4.bis, q4.frist) == (date(2026, 10, 1), date(2027, 1, 1), date(2027, 1, 10))
    assert q4.elster_zeitraum.startswith("44")
    assert ustva.Zeitraum("monat", 2026, 11).elster_zeitraum.startswith("11")
    with pytest.raises(bh.Fehler):
        ustva.zeitraum_aus("quartal", "2026", "5")


def test_kennzahlen(tmp_path):
    con = verbinden(tmp_path / "t.db")
    _buche(con, "2026-11-12", "ausgang", "Müller GmbH", 595000, "3", "1200", "4400")    # 5.000 + 950 USt
    _buche(con, "2026-11-13", "ausgang", "Buchladen", 10750, "2", "1200", "4300")        # 100,47 + 7,03
    _buche(con, "2026-11-02", "eingang", "Telekom", 5949, "9", "6805", "1800")           # VSt 9,50
    _buche(con, "2026-11-10", "eingang", "Hotel", 10700, "8", "6650", "1800")            # VSt 7,00
    _buche(con, "2026-12-01", "eingang", "Dezember", 11900, "9", "6815", "1800")         # anderer Monat
    _buche(con, "2026-11-20", "eingang", "Offen", 11900, "9", "6815", "1800", freigeben=False)

    va = ustva.berechnen(con, ustva.Zeitraum("monat", 2026, 11))
    assert va.kz("81").bemessung_euro == 5000 and va.kz("81").steuer_elster_cent == 95000
    assert va.kz("86").bemessung_euro == 100 and va.kz("86").steuer_elster_cent == 700
    assert va.kz("66").steuer_cent == 1650
    assert va.vorauszahlung_cent == 95000 + 700 - 1650
    assert va.gebuchte_differenz_cent == 3      # 7,03 gebucht, ELSTER rechnet 100 € × 7 % = 7,00
    assert va.anzahl_buchungen == 4
    assert any("warten noch auf Freigabe" in h for h in va.hinweise)

    q4 = ustva.berechnen(con, ustva.Zeitraum("quartal", 2026, 4))
    assert q4.kz("66").steuer_cent == 1650 + 1900


def test_erstattung_und_seite(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    con = c.app.state.con
    _buche(con, "2026-10-05", "eingang", "Büro Schmidt", 119000, "9", "6815", "3300")
    _buche(con, "2026-10-06", "ausgang", "Kunde Ausland", 50000, "", "1200", "4400")
    r = c.get("/ustva?art=monat&jahr=2026&monat=10")
    assert r.status_code == 200
    assert "Erstattung vom Finanzamt" in r.text and "190,00 €" in r.text
    assert "ohne Umsatzsteuer" in r.text and "Kunde Ausland" in r.text
    assert "10 – Oktober" in r.text
    r = c.get("/ustva?art=quartal&jahr=2026&quartal=4")
    assert "44 – IV. Quartal" in r.text and 'name="quartal"' in r.text
    assert c.get("/ustva").status_code == 200
    assert "gültigen Zeitraum" in c.get("/ustva?art=monat&jahr=2026&monat=13").text
