from datetime import date

import pytest

from hka_tax import bank
from hka_tax import buchhaltung as bh
from hka_tax.db import verbinden

SPARKASSE = """Kontoauszug;DE00
Buchungstag;Valutadatum;Beguenstigter/Zahlungspflichtiger;Verwendungszweck;Betrag;Waehrung
02.11.2026;02.11.2026;Büro Schmidt KG;Rechnung 4711;-119,00;EUR
05.11.2026;05.11.2026;Müller GmbH;AR-1001;5.950,00;EUR
28.11.2026;28.11.2026;;Kontoführungsentgelt;-9,90;EUR
03.10.2026;03.10.2026;Alt;Vormonat;-1,00;EUR
""".encode("cp1252")

CAMT = b"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>
<Ntry><Amt Ccy="EUR">119.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-11-02</Dt></BookgDt>
 <NtryDtls><TxDtls><RltdPties><Cdtr><Nm>Buero Schmidt KG</Nm></Cdtr><CdtrAcct><Id><IBAN>DE11</IBAN></Id></CdtrAcct></RltdPties>
 <RmtInf><Ustrd>Rechnung 4711</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="EUR">5950.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-11-05</Dt></BookgDt>
 <NtryDtls><TxDtls><RltdPties><Dbtr><Nm>Mueller GmbH</Nm></Dbtr></RltdPties><RmtInf><Ustrd>AR-1001</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
</Stmt></BkToCstmrStmt></Document>"""


@pytest.fixture
def con():
    c = verbinden(":memory:")
    for b in [
        bh.BelegEingabe("4711", "2026-10-28", "eingang", "Büro Schmidt KG", "Toner", 11900, "offen"),
        bh.BelegEingabe("AR-1001", "2026-10-30", "ausgang", "Müller GmbH", "Beratung", 595000, "offen"),
    ]:
        bh.beleg_anlegen(c, b)
    for v in bh.offene_vorschlaege(c):
        bh.freigeben(c, v["id"])
    c.commit()
    return c


def test_csv_lesen():
    u = bank.lies_csv(SPARKASSE)
    assert len(u) == 4
    assert (u[0].datum, u[0].betrag_cent, u[0].name, u[0].zweck) == ("2026-11-02", -11900, "Büro Schmidt KG", "Rechnung 4711")
    assert u[1].betrag_cent == 595000


def test_csv_mit_soll_haben_spalten_und_komma():
    daten = b"Datum,Empfaenger,Verwendungszweck,Soll,Haben\n2026-11-01,Aral,Tanken,84.50,\n2026-11-02,Kunde,Zahlung,,100.00\n"
    u = bank.lies_csv(daten)
    assert [x.betrag_cent for x in u] == [-8450, 10000]


def test_camt_lesen():
    u = bank.lies_camt(CAMT)
    assert [(x.betrag_cent, x.name, x.zweck) for x in u] == [
        (-11900, "Buero Schmidt KG", "Rechnung 4711"), (595000, "Mueller GmbH", "AR-1001")]
    assert u[0].iban == "DE11"


def test_import_ziffert_aus_und_schlaegt_vor(con):
    erg = bank.importieren(con, bank.lies_csv(SPARKASSE), "2026-11")
    assert (erg.neu, erg.zugeordnet, erg.ausserhalb) == (3, 2, 1)

    offen = {v["buchungstext"]: v for v in bh.offene_vorschlaege(con)}
    zahlung = next(v for v in offen.values() if v["ausgleich_nr"] == "4711")
    assert (zahlung["soll"], zahlung["haben"], zahlung["bu"]) == ("3300", "1800", "")
    assert zahlung["sicherheit"] >= 90
    eingang = next(v for v in offen.values() if v["ausgleich_nr"] == "AR-1001")
    assert (eingang["soll"], eingang["haben"]) == ("1800", "1200")
    gebuehr = next(v for v in offen.values() if not v["ausgleich_nr"])
    assert (gebuehr["soll"], gebuehr["haben"]) == ("6855", "1800")

    # Während die Ausgleiche in Prüfung sind, sind die Rechnungen nicht mehr offen.
    assert bank.offene_posten(con) == []

    for v in bh.offene_vorschlaege(con):
        bh.freigeben(con, v["id"])
    con.commit()
    saldo = lambda k: con.execute("SELECT SUM(soll_cent-haben_cent) FROM buchungen WHERE konto=?", (k,)).fetchone()[0]
    assert saldo("3300") == 0 and saldo("1200") == 0
    assert saldo("1800") == 595000 - 11900 - 990
    # Ausgleich lernt nichts für den Partner
    assert con.execute("SELECT COUNT(*) FROM lernregeln WHERE konto IN ('3300','1200')").fetchone()[0] == 0


def test_doppelter_import_wird_erkannt(con):
    bank.importieren(con, bank.lies_csv(SPARKASSE), None)
    erg = bank.importieren(con, bank.lies_csv(SPARKASSE), None)
    assert erg.neu == 0 and erg.doppelt == 4


def test_abgelehnter_ausgleich_macht_rechnung_wieder_offen(con):
    bank.importieren(con, bank.lies_camt(CAMT), None)
    v = next(v for v in bh.offene_vorschlaege(con) if v["ausgleich_nr"] == "4711")
    bh.ablehnen(con, v["id"])
    assert [p["belegnr"] for p in bank.offene_posten(con)] == ["4711"]


def test_bereits_per_bank_erfasst_wird_nicht_doppelt_gebucht():
    c = verbinden(":memory:")
    bh.beleg_anlegen(c, bh.BelegEingabe("RE-1", "2026-11-01", "eingang", "Telekom", "Mobilfunk", 5949, "bank"))
    u = [bank.Umsatz("2026-11-03", -5949, "Telekom Deutschland GmbH", "RE-1")]
    erg = bank.importieren(c, u, None)
    assert erg.bereits_erfasst == 1
    assert len(bh.offene_vorschlaege(c)) == 1  # nur der ursprüngliche


def test_gleicher_betrag_zweimal_ist_unsicher():
    posten = [
        {"id": 1, "art": "eingang", "brutto_cent": 1000, "belegnr": "A", "partner": "X", "datum": "2026-11-01"},
        {"id": 2, "art": "eingang", "brutto_cent": 1000, "belegnr": "B", "partner": "Y", "datum": "2026-11-02"},
    ]
    p, sicherheit, begr = bank.finde_offenen_posten(bank.Umsatz("2026-11-05", -1000, "Z", "Zahlung"), posten)
    assert sicherheit < 50 and "2 Rechnungen" in begr
    p, sicherheit, _ = bank.finde_offenen_posten(bank.Umsatz("2026-11-05", -1000, "Z", "Rechnung B"), posten)
    assert p["id"] == 2 and sicherheit >= 90


def test_vormonat():
    assert bank.vormonat(date(2026, 1, 15)) == "2025-12"
    assert bank.vormonat(date(2026, 12, 4)) == "2026-11"


def test_alte_datenbank_wird_migriert(tmp_path):
    import sqlite3
    pfad = tmp_path / "alt.db"
    alt = sqlite3.connect(pfad)
    alt.execute("CREATE TABLE vorschlaege (id INTEGER PRIMARY KEY, beleg_id INTEGER, soll TEXT, haben TEXT, bu TEXT,"
                " buchungstext TEXT, begruendung TEXT, hinweise TEXT, sicherheit INTEGER, status TEXT, geprueft_am TEXT)")
    alt.commit(); alt.close()
    c = verbinden(pfad)
    assert "ausgleich_beleg_id" in {r["name"] for r in c.execute("PRAGMA table_info(vorschlaege)")}


def test_kontoauszug_beleg_ist_nicht_als_beleg_aenderbar(con):
    bank.importieren(con, bank.lies_camt(CAMT), None)
    v = bh.offene_vorschlaege(con)[0]
    with pytest.raises(bh.Fehler):
        bh.beleg_laden(con, v["beleg_id"])
