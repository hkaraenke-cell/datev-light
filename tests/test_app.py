from fastapi.testclient import TestClient

from datev_light.app import create_app


def test_durchlauf(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    assert c.get("/").status_code == 200

    r = c.post("/belege/neu", data=dict(belegnr="A1", datum="2026-11-02", art="eingang",
                                         partner="Telekom", beschreibung="Mobilfunk",
                                         betrag="59,49", zahlungsart="bank"),
               files={"datei": ("rechnung.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert r.status_code == 200 and "Beleg gespeichert" in r.text

    seite = c.get("/pruefen").text
    assert "Telekom" in seite and "6805" in seite and "Beleg ansehen" in seite

    r = c.post("/pruefen", data={"auswahl": "1", "soll_1": "6805", "haben_1": "1800", "bu_1": "9", "text_1": "Telekom"})
    assert "1 Buchung(en) freigegeben" in r.text

    j = c.get("/journal").text
    assert "1406" in j and "9,50 €" in j
    csv = c.get("/journal.csv").text
    assert "6805;Telefon;49,99" in csv


def test_fehleingabe_bleibt_im_formular(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/belege/neu", data=dict(datum="2026-11-02", art="eingang", partner="X", betrag="abc"))
    assert "kein gültiger Betrag" in r.text and 'value="X"' in r.text


def test_beispieldaten(tmp_path):
    c = TestClient(create_app(tmp_path / "t.db"))
    r = c.post("/beispieldaten")
    assert "8 Beispielbelege" in r.text
    for p in ("/", "/journal", "/konten"):
        assert c.get(p).status_code == 200
