from fastapi.testclient import TestClient

from hka_tax import buchhaltung as bh
from hka_tax.app import create_app


def test_journal_filter(tmp_path):
    app = create_app(tmp_path / "t.db")
    con = app.state.con
    c = TestClient(app)
    for nr, datum, partner, cent in [("A", "2026-10-05", "Telekom", 11900), ("B", "2026-11-10", "Büro Schmidt KG", 5950)]:
        bid = bh.beleg_anlegen(con, bh.BelegEingabe(nr, datum, "eingang", partner, "Telefon" if nr == "A" else "Toner", cent, "bank"))
        vid = con.execute("SELECT id FROM vorschlaege WHERE beleg_id=?", (bid,)).fetchone()[0]
        bh.freigeben(con, vid)
    con.commit()
    alle = c.get("/journal").text
    assert "Telekom" in alle and "Büro Schmidt" in alle
    nov = c.get("/journal?von=2026-11-01&bis=2026-11-30").text
    assert "Büro Schmidt" in nov and "Telekom" not in nov
    k = c.get("/journal?konto=6805").text
    assert "Telekom" in k and "Büro Schmidt" not in k and "Saldo im Zeitraum" in k
    bank = c.get("/journal?konto=1800").text
    assert "Telekom" in bank and "Büro Schmidt" in bank
    csv = c.get("/journal.csv?von=2026-11-01").text
    assert "Telekom" not in csv
    assert c.get("/journal?von=quatsch&konto=x").status_code == 200
    assert c.get("/journal?zeitraum=vormonat").status_code == 200
