"""Bankumsätze einlesen (CSV oder CAMT.053) und offenen Rechnungen zuordnen (Ausziffern).

Ablauf:
1. Kontoauszug-Datei einlesen -> Liste von Umsätzen.
2. Jeder neue Umsatz wird gespeichert (Dubletten werden übersprungen).
3. Passt ein Umsatz zu einer offenen Rechnung, entsteht ein Ausgleichs-Vorschlag
   (z. B. Soll 3300 an Haben 1800). Sonst ein normaler Buchungsvorschlag
   über das Bankkonto (z. B. Bankgebühren 6855 an 1800).
Alle Vorschläge landen in „Prüfen & freigeben“.

ANNAHME: Die direkte Bank-Schnittstelle (FinTS/PSD2) folgt später. Bis dahin
lädt man den Kontoauszug im Online-Banking als CSV oder CAMT.053 (XML) herunter.
"""

import csv
import hashlib
import io
import re
import sqlite3
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

from . import buchhaltung as bh
from .vorschlag import partner_schluessel


@dataclass
class Umsatz:
    datum: str          # ISO
    betrag_cent: int    # negativ = Abgang, positiv = Eingang
    name: str
    zweck: str
    iban: str = ""


# ---------- Einlesen ----------

def _datum(text: str) -> str:
    t = text.strip()
    if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", t):
        tag, monat, jahr = m.groups()
        if len(jahr) == 2:
            jahr = "20" + jahr
        return f"{int(jahr):04d}-{int(monat):02d}-{int(tag):02d}"
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}).*", t):
        return "-".join(m.groups())
    raise bh.Fehler(f"Unbekanntes Datumsformat: „{text}“")


def _betrag(text: str) -> int:
    t = text.strip().replace("€", "").replace("EUR", "").replace(" ", "").replace("\xa0", "")
    negativ = t.startswith("-") or t.endswith("-")
    t = t.strip("+-")
    if not t:
        return 0
    cent = bh.parse_betrag(t) if t.strip("0,.") else 0
    return -cent if negativ else cent


SPALTEN = {
    "datum": ["buchungstag", "buchungsdatum", "datum", "valutadatum", "wertstellung"],
    "betrag": ["betrag (€)", "betrag (eur)", "betrag", "umsatz in eur", "umsatz"],
    "soll": ["soll", "belastung", "ausgang"],
    "haben": ["haben", "gutschrift", "eingang"],
    "name": ["beguenstigter/zahlungspflichtiger", "begünstigter/zahlungspflichtiger", "zahlungsempfänger*in",
             "zahlungsempfänger", "zahlungspflichtige*r", "auftraggeber / begünstigter", "auftraggeber/empfänger",
             "auftraggeber", "empfänger", "gegenpartei", "name"],
    "zweck": ["verwendungszweck", "zweck", "beschreibung", "buchungstext"],
    "iban": ["iban", "kontonummer/iban", "iban auftraggeber"],
}


def _spalte(kopf: list[str], art: str) -> int | None:
    normal = [k.strip().strip('"').lower() for k in kopf]
    for kandidat in SPALTEN[art]:
        for i, k in enumerate(normal):
            if k == kandidat:
                return i
    for kandidat in SPALTEN[art]:
        for i, k in enumerate(normal):
            if kandidat in k:
                return i
    return None


def lies_csv(daten: bytes) -> list[Umsatz]:
    """Liest gängige CSV-Exporte deutscher Banken (Sparkasse, Volksbank, DKB, Commerzbank, ING …)."""
    for kodierung in ("utf-8-sig", "cp1252"):
        try:
            text = daten.decode(kodierung)
            break
        except UnicodeDecodeError:
            continue
    zeilen = text.splitlines()

    # Kopfzeile suchen: manche Banken haben Vorspann-Zeilen (Kontonummer, Zeitraum …).
    for start, zeile in enumerate(zeilen[:40]):
        z = zeile.lower()
        if ("betrag" in z or "umsatz" in z or ("soll" in z and "haben" in z)) and ("buchung" in z or "datum" in z):
            break
    else:
        raise bh.Fehler("In der CSV-Datei wurde keine Kopfzeile mit Datum und Betrag gefunden.")

    trenner = ";" if zeilen[start].count(";") >= zeilen[start].count(",") else ","
    leser = csv.reader(io.StringIO("\n".join(zeilen[start:])), delimiter=trenner)
    kopf = next(leser)
    i_datum, i_betrag = _spalte(kopf, "datum"), _spalte(kopf, "betrag")
    i_soll, i_haben = _spalte(kopf, "soll"), _spalte(kopf, "haben")
    i_name, i_zweck, i_iban = _spalte(kopf, "name"), _spalte(kopf, "zweck"), _spalte(kopf, "iban")
    if i_datum is None or (i_betrag is None and (i_soll is None or i_haben is None)):
        raise bh.Fehler("Die Spalten für Datum und Betrag wurden nicht erkannt.")

    def feld(reihe, i):
        return reihe[i].strip() if i is not None and i < len(reihe) else ""

    umsaetze = []
    for reihe in leser:
        if not reihe or not feld(reihe, i_datum):
            continue
        try:
            datum = _datum(feld(reihe, i_datum))
        except bh.Fehler:
            continue  # Summenzeilen o. Ä.
        if i_betrag is not None:
            betrag = _betrag(feld(reihe, i_betrag))
        else:
            betrag = _betrag(feld(reihe, i_haben) or "0") - abs(_betrag(feld(reihe, i_soll) or "0"))
        if betrag == 0:
            continue
        umsaetze.append(Umsatz(datum, betrag, feld(reihe, i_name), " ".join(feld(reihe, i_zweck).split()),
                               feld(reihe, i_iban)))
    return umsaetze


def lies_camt(daten: bytes) -> list[Umsatz]:
    """Liest CAMT.053 (ISO 20022), das Standardformat für Kontoauszüge."""
    try:
        wurzel = ET.fromstring(daten)
    except ET.ParseError as e:
        raise bh.Fehler(f"Die XML-Datei ist nicht lesbar: {e}") from None

    def kinder(el, name):
        return [c for c in el.iter() if c.tag.split("}")[-1] == name]

    def text(el, *pfad):
        aktuell = [el]
        for name in pfad:
            aktuell = [c for e in aktuell for c in e if c.tag.split("}")[-1] == name]
            if not aktuell:
                return ""
        return (aktuell[0].text or "").strip()

    umsaetze = []
    for ntry in kinder(wurzel, "Ntry"):
        betrag = bh.parse_betrag(text(ntry, "Amt"))
        if text(ntry, "CdtDbtInd") == "DBIT":
            betrag = -betrag
        datum = text(ntry, "BookgDt", "Dt") or text(ntry, "BookgDt", "DtTm")[:10] or text(ntry, "ValDt", "Dt")
        gegen = "Cdtr" if betrag < 0 else "Dbtr"
        name = iban = ""
        zweck_teile = []
        for tx in kinder(ntry, "TxDtls"):
            name = name or text(tx, "RltdPties", gegen, "Nm") or text(tx, "RltdPties", gegen, "Pty", "Nm")
            iban = iban or text(tx, "RltdPties", gegen + "Acct", "Id", "IBAN")
            zweck_teile += [(u.text or "").strip() for u in kinder(tx, "Ustrd")]
        if not zweck_teile:
            zweck_teile = [text(ntry, "AddtlNtryInf")]
        umsaetze.append(Umsatz(_datum(datum), betrag, name, " ".join(" ".join(zweck_teile).split()), iban))
    return umsaetze


def lies_datei(dateiname: str, daten: bytes) -> list[Umsatz]:
    if dateiname.lower().endswith(".xml") or daten.lstrip()[:5] == b"<?xml":
        return lies_camt(daten)
    return lies_csv(daten)


# ---------- Offene Posten ----------

def offene_posten(con: sqlite3.Connection) -> list[dict]:
    """Rechnungen mit Bezahlung „offen“ (freigegeben oder noch in Prüfung), die noch nicht ausgeglichen sind."""
    rows = con.execute(
        "SELECT b.*, v.status AS vorschlag_status FROM belege b JOIN vorschlaege v ON v.beleg_id = b.id"
        " WHERE b.zahlungsart = 'offen' AND v.status IN ('offen', 'freigegeben') AND v.ausgleich_beleg_id IS NULL"
        "   AND NOT EXISTS (SELECT 1 FROM vorschlaege a WHERE a.ausgleich_beleg_id = b.id"
        "                   AND a.status IN ('offen', 'freigegeben'))"
        " ORDER BY b.datum"
    ).fetchall()
    return [dict(r) for r in rows]


def _woerter(text: str) -> set[str]:
    return {w for w in partner_schluessel(text).split() if len(w) >= 3}


def finde_offenen_posten(u: Umsatz, posten: list[dict]) -> tuple[dict, int, str] | None:
    """Sucht die offene Rechnung, die zu diesem Umsatz passt. Gibt (Posten, Sicherheit, Begründung)."""
    art = "eingang" if u.betrag_cent < 0 else "ausgang"
    kandidaten = []
    for p in posten:
        if p["art"] != art or p["brutto_cent"] != abs(u.betrag_cent):
            continue
        punkte, gruende = 0, ["Betrag stimmt"]
        nr = p["belegnr"].strip()
        if nr and nr != "-" and re.search(rf"(?<![\w]){re.escape(nr)}(?![\w])", u.zweck, re.I):
            punkte += 2
            gruende.append(f"Rechnungsnummer {nr} im Verwendungszweck")
        if _woerter(p["partner"]) & (_woerter(u.name) | _woerter(u.zweck)):
            punkte += 1
            gruende.append("Name passt")
        kandidaten.append((punkte, p, gruende))
    if not kandidaten:
        return None
    kandidaten.sort(key=lambda k: (-k[0], k[1]["datum"]))
    punkte, p, gruende = kandidaten[0]
    eindeutig = len(kandidaten) == 1 or kandidaten[1][0] < punkte
    sicherheit = {0: 55, 1: 80, 2: 90}.get(punkte, 97)
    if not eindeutig:
        sicherheit = min(sicherheit, 45)
        gruende.append(f"{len(kandidaten)} Rechnungen mit gleichem Betrag, bitte prüfen")
    return p, sicherheit, ", ".join(gruende) + "."


def bereits_erfasste(con: sqlite3.Connection) -> list[dict]:
    """Belege, die schon als „per Bank bezahlt“ erfasst wurden und noch keinem Umsatz zugeordnet sind."""
    rows = con.execute(
        "SELECT b.* FROM belege b JOIN vorschlaege v ON v.beleg_id = b.id"
        " WHERE b.zahlungsart = 'bank' AND v.status IN ('offen', 'freigegeben')"
        "   AND NOT EXISTS (SELECT 1 FROM bankumsaetze u WHERE u.beleg_id = b.id)"
        " ORDER BY b.datum"
    ).fetchall()
    return [dict(r) for r in rows]


def finde_bereits_erfasst(u: Umsatz, belege: list[dict], tage: int = 14) -> dict | None:
    """Gleicher Betrag, gleiche Richtung, Datum höchstens `tage` auseinander."""
    art = "eingang" if u.betrag_cent < 0 else "ausgang"
    ud = date.fromisoformat(u.datum)
    passend = [b for b in belege if b["art"] == art and b["brutto_cent"] == abs(u.betrag_cent)
               and abs((date.fromisoformat(b["datum"]) - ud).days) <= tage]
    passend.sort(key=lambda b: abs((date.fromisoformat(b["datum"]) - ud).days))
    return passend[0] if passend else None


# ---------- Import ----------

@dataclass
class ImportErgebnis:
    neu: int = 0
    zugeordnet: int = 0
    bereits_erfasst: int = 0
    doppelt: int = 0
    ausserhalb: int = 0
    ki_zugeordnet: int = 0      # davon von der KI zugeordnet
    ki_konten: int = 0          # Kontovorschläge der KI für die übrigen Umsätze
    ki_fehler: str = ""


def _schluessel(u: Umsatz, nr: int) -> str:
    roh = f"{u.datum}|{u.betrag_cent}|{u.name}|{u.zweck}|{u.iban}|{nr}"
    return hashlib.sha256(roh.encode()).hexdigest()


def importieren(con: sqlite3.Connection, umsaetze: list[Umsatz], monat: str | None,
                ki_helfer=None) -> ImportErgebnis:
    """monat: 'JJJJ-MM' -> nur Umsätze dieses Monats; None -> alle.

    ki_helfer: optional Funktion (umsaetze, posten) -> Zuordnungen (siehe ki.bank_zuordnen),
    die für Umsätze ohne Treffer eine Rechnung oder ein Konto vorschlägt.
    """
    erg = ImportErgebnis()
    ohne_treffer: list[tuple[int, Umsatz]] = []
    gesehen: dict[str, int] = {}
    posten = offene_posten(con)
    bank_belege = bereits_erfasste(con)

    for u in umsaetze:
        if monat and not u.datum.startswith(monat):
            erg.ausserhalb += 1
            continue
        basis = f"{u.datum}|{u.betrag_cent}|{u.name}|{u.zweck}"
        gesehen[basis] = gesehen.get(basis, 0) + 1
        schluessel = _schluessel(u, gesehen[basis])
        if con.execute("SELECT 1 FROM bankumsaetze WHERE schluessel=?", (schluessel,)).fetchone():
            erg.doppelt += 1
            continue

        # Schon als „per Bank bezahlt“ erfasst? Dann nur verknüpfen, nicht doppelt buchen.
        erfasst = finde_bereits_erfasst(u, bank_belege)
        if erfasst:
            bank_belege.remove(erfasst)
            con.execute(
                "INSERT INTO bankumsaetze (schluessel, datum, betrag_cent, name, zweck, iban, beleg_id, zuordnung)"
                " VALUES (?,?,?,?,?,?,?, 'bereits_erfasst')",
                (schluessel, u.datum, u.betrag_cent, u.name, u.zweck, u.iban, erfasst["id"]),
            )
            erg.neu += 1
            erg.bereits_erfasst += 1
            continue

        art = "eingang" if u.betrag_cent < 0 else "ausgang"
        partner = u.name or "Bank"
        treffer = finde_offenen_posten(u, posten)

        # Der Kontoauszug ist der Beleg für diese Buchung.
        beleg_id = bh.beleg_anlegen(con, bh.BelegEingabe(
            belegnr=f"KA {u.datum}", datum=u.datum, art=art, partner=partner,
            beschreibung=u.zweck[:200], brutto_cent=abs(u.betrag_cent), zahlungsart="bank"),
            vorschlag=treffer is None)

        if treffer:
            p, sicherheit, begruendung = treffer
            posten.remove(p)
            if art == "eingang":
                soll, haben = "3300", "1800"
            else:
                soll, haben = "1800", "1200"
            con.execute(
                "INSERT INTO vorschlaege (beleg_id, soll, haben, bu, buchungstext, begruendung, hinweise,"
                " sicherheit, ausgleich_beleg_id) VALUES (?,?,?,?,?,?,?,?,?)",
                (beleg_id, soll, haben, "", f"Zahlung {p['belegnr']} {p['partner']}"[:60],
                 f"Ausgleich der offenen Rechnung {p['belegnr']} von {p['partner']}: {begruendung}",
                 "", sicherheit, p["id"]),
            )
            erg.zugeordnet += 1
        else:
            ohne_treffer.append((beleg_id, u))
        if not treffer and art == "ausgang":
            # Geldeingang ohne passende Rechnung: Vorschlag mit Hinweis abschwächen.
            con.execute(
                "UPDATE vorschlaege SET sicherheit = MIN(sicherheit, 40),"
                " hinweise = TRIM(hinweise || char(10) || ?) WHERE beleg_id = ?",
                ("Geldeingang ohne passende offene Rechnung. Ist die Ausgangsrechnung schon erfasst?", beleg_id),
            )

        con.execute(
            "INSERT INTO bankumsaetze (schluessel, datum, betrag_cent, name, zweck, iban, beleg_id, zuordnung)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (schluessel, u.datum, u.betrag_cent, u.name, u.zweck, u.iban, beleg_id,
             "ausgleich" if treffer else "vorschlag"),
        )
        erg.neu += 1

    if ki_helfer and ohne_treffer:
        _ki_nacharbeiten(con, ohne_treffer, posten, ki_helfer, erg)
    con.commit()
    return erg


def _ki_nacharbeiten(con: sqlite3.Connection, ohne_treffer: list[tuple[int, Umsatz]], posten: list[dict],
                     ki_helfer, erg: ImportErgebnis) -> None:
    """Fragt die KI zu Umsätzen ohne Treffer: passende offene Rechnung oder sonst ein Konto."""
    from .skr04 import KONTEN, STEUERSCHLUESSEL
    try:
        antworten = ki_helfer(
            [dict(nr=i, datum=u.datum, betrag_cent=u.betrag_cent, name=u.name, zweck=u.zweck)
             for i, (_, u) in enumerate(ohne_treffer)], posten)
    except Exception as e:  # KI ist nur eine Hilfe; der Import gilt trotzdem
        erg.ki_fehler = str(e) or "KI nicht erreichbar."
        return
    nach_id = {p["id"]: p for p in posten}
    for a in antworten:
        try:
            beleg_id, u = ohne_treffer[int(a.get("nr", -1))]
        except (IndexError, TypeError, ValueError):
            continue
        art = "eingang" if u.betrag_cent < 0 else "ausgang"
        begr = (a.get("begruendung") or "").strip()[:300]
        v = con.execute("SELECT id, begruendung FROM vorschlaege WHERE beleg_id=? AND status='offen'",
                        (beleg_id,)).fetchone()
        if not v:
            continue
        p = nach_id.get(a.get("rechnung_id") or 0)
        if p and p["art"] == art:
            if p["brutto_cent"] == abs(u.betrag_cent):
                soll, haben = ("3300", "1800") if art == "eingang" else ("1800", "1200")
                con.execute(
                    "UPDATE vorschlaege SET soll=?, haben=?, bu='', buchungstext=?, begruendung=?, hinweise='',"
                    " sicherheit=60, ausgleich_beleg_id=? WHERE id=?",
                    (soll, haben, f"Zahlung {p['belegnr']} {p['partner']}"[:60],
                     f"KI-Zuordnung: Ausgleich der offenen Rechnung {p['belegnr']} von {p['partner']}. {begr}",
                     p["id"], v["id"]))
                con.execute("UPDATE bankumsaetze SET zuordnung='ausgleich' WHERE beleg_id=?", (beleg_id,))
                del nach_id[p["id"]]
                erg.zugeordnet += 1
                erg.ki_zugeordnet += 1
            else:
                diff = bh.euro(abs(abs(u.betrag_cent) - p["brutto_cent"]))
                con.execute(
                    "UPDATE vorschlaege SET hinweise = TRIM(hinweise || char(10) || ?) WHERE id=?",
                    (f"Laut KI vermutlich Zahlung zur Rechnung {p['belegnr']} von {p['partner']} "
                     f"(Differenz {diff}, z. B. Skonto oder Teilzahlung). Das bitte noch von Hand buchen. {begr}",
                     v["id"]))
            continue
        konto = a.get("konto") or ""
        if konto not in KONTEN or konto in ("1800", "1600", "1200", "3300") or v["begruendung"].startswith("Gelernt"):
            continue
        bu = a.get("steuerschluessel") if a.get("steuerschluessel") in STEUERSCHLUESSEL else ""
        soll, haben = (konto, "1800") if art == "eingang" else ("1800", konto)
        con.execute("UPDATE vorschlaege SET soll=?, haben=?, bu=?, begruendung=?, sicherheit=MAX(sicherheit, 60)"
                    " WHERE id=?", (soll, haben, bu, f"KI-Vorschlag: {begr}" if begr else "KI-Vorschlag.", v["id"]))
        erg.ki_konten += 1


def vormonat(heute: date | None = None) -> str:
    h = heute or date.today()
    return f"{h.year - 1}-12" if h.month == 1 else f"{h.year}-{h.month - 1:02d}"


def letzte_umsaetze(con: sqlite3.Connection, anzahl: int = 200) -> list[dict]:
    rows = con.execute(
        "SELECT u.*, v.status, v.soll, v.haben, v.ausgleich_beleg_id, ob.belegnr AS ausgleich_nr,"
        "       b.belegnr AS beleg_nr, b.partner AS beleg_partner"
        " FROM bankumsaetze u"
        " LEFT JOIN belege b ON b.id = u.beleg_id"
        " LEFT JOIN vorschlaege v ON v.beleg_id = u.beleg_id"
        " LEFT JOIN belege ob ON ob.id = v.ausgleich_beleg_id"
        " ORDER BY u.datum DESC, u.id DESC LIMIT ?",
        (anzahl,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------- Fehlende Belege ----------

def fehlende_belege(con: sqlite3.Connection) -> list[dict]:
    """Bankumsätze, zu denen keine Rechnung/Quittung als Datei vorliegt.

    Maßgeblich ist bei einem Ausgleich die ausgeglichene Rechnung, sonst der Beleg,
    der zum Umsatz gehört. Abgelehnte Vorschläge und Belege mit Verzicht-Grund
    zählen nicht.
    """
    rows = con.execute(
        "SELECT u.id AS umsatz_id, u.datum, u.betrag_cent, u.name, u.zweck,"
        "       COALESCE(v.ausgleich_beleg_id, u.beleg_id) AS beleg_id, v.status,"
        "       z.belegnr AS ziel_nr, z.partner AS ziel_partner"
        " FROM bankumsaetze u"
        " LEFT JOIN vorschlaege v ON v.beleg_id = u.beleg_id"
        " JOIN belege z ON z.id = COALESCE(v.ausgleich_beleg_id, u.beleg_id)"
        " WHERE z.datei IS NULL AND z.ohne_beleg_grund IS NULL"
        "   AND COALESCE(v.status, 'offen') <> 'abgelehnt'"
        " ORDER BY u.datum DESC, u.id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def datei_anhaengen(con: sqlite3.Connection, beleg_id: int, datei: str) -> None:
    if not con.execute("SELECT 1 FROM belege WHERE id=?", (beleg_id,)).fetchone():
        raise bh.Fehler("Diesen Beleg gibt es nicht.")
    con.execute("UPDATE belege SET datei=?, ohne_beleg_grund=NULL WHERE id=?", (datei, beleg_id))
    con.commit()


def ohne_beleg(con: sqlite3.Connection, beleg_id: int, grund: str) -> None:
    grund = grund.strip()
    if not grund:
        raise bh.Fehler("Bitte kurz angeben, warum kein Beleg nötig ist.")
    con.execute("UPDATE belege SET ohne_beleg_grund=? WHERE id=?", (grund[:200], beleg_id))
    con.commit()
