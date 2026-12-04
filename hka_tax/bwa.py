"""Kompakte BWA (kurzfristige Erfolgsrechnung) für die Übersicht.

Angelehnt an den Aufbau der klassischen BWA-Form 01, aber bewusst einfach:
Umsatz, Material/Wareneinsatz, Rohertrag, Kostenblöcke, Ergebnis.
Grundlage sind nur freigegebene Buchungen (Journal), Datum = Belegdatum.

ANNAHMEN (bitte mit der Steuerberatung abgleichen):
- Zuordnung nach SKR04-Kontenbereichen wie in BEREICHE unten.
- Ergebnis vor Ertragsteuern: Konten 7600-7699 (Körperschaft-/Gewerbesteuer)
  bleiben außen vor.
- Keine Abgrenzungen, keine Bestandsveränderungen, keine Abschreibungen, die
  nicht gebucht wurden. Die BWA ist damit so gut wie die gebuchten Belege.
"""

import sqlite3
from dataclasses import dataclass, field

# (Schlüssel, Bezeichnung, Kontenbereiche von-bis, Vorzeichen)
# Vorzeichen +1: Ertrag (Haben - Soll), -1: Aufwand (Soll - Haben)
BEREICHE = [
    ("umsatz", "Umsatzerlöse", [(4000, 4799)], +1),
    ("material", "Material / Wareneinsatz", [(5000, 5999)], -1),
    ("personal", "Personalkosten", [(6000, 6199)], -1),
    ("raum", "Raumkosten", [(6305, 6349)], -1),
    ("abschreibung", "Abschreibungen", [(6200, 6299)], -1),
    ("sonstige", "Sonstige Kosten", [(6300, 6304), (6350, 6999)], -1),
    ("sonst_ertrag", "Sonstige betriebliche Erträge", [(4800, 4999)], +1),
    ("neutral", "Zinsen und Sonstiges", [(7000, 7599)], +1),
]


@dataclass
class Zeile:
    schluessel: str
    name: str
    monat: int
    jahr: int
    art: str = "posten"  # posten | zwischen | ergebnis
    erklaerung: str = ""


@dataclass
class Bwa:
    monat: str  # yyyy-mm
    zeilen: list[Zeile] = field(default_factory=list)
    hat_daten: bool = False

    @property
    def monat_name(self) -> str:
        return monat_name(self.monat)

    @property
    def jahr(self) -> str:
        return self.monat[:4]


MONATE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember"]


def monat_name(ym: str) -> str:
    return f"{MONATE[int(ym[5:7]) - 1]} {ym[:4]}"


def bereich(konto: str) -> str | None:
    if not konto.isdigit():
        return None
    nr = int(konto)
    for key, _, spannen, _ in BEREICHE:
        if any(a <= nr <= b for a, b in spannen):
            return key
    return None


def monate_mit_buchungen(con: sqlite3.Connection) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT DISTINCT substr(datum, 1, 7) FROM buchungen ORDER BY 1 DESC")]


def berechnen(con: sqlite3.Connection, monat: str | None = None) -> Bwa:
    """BWA für den Monat (yyyy-mm) und das Jahr bis einschließlich dieses Monats.

    Ohne Angabe: der letzte Monat, in dem es freigegebene Buchungen gibt.
    """
    monate = monate_mit_buchungen(con)
    if not monat:
        from datetime import date
        monat = monate[0] if monate else date.today().strftime("%Y-%m")

    werte = {k: [0, 0] for k, *_ in BEREICHE}  # [monat, jahr]
    rows = con.execute(
        "SELECT substr(datum, 1, 7) AS ym, konto, SUM(haben_cent - soll_cent) AS saldo "
        "FROM buchungen WHERE datum >= ? AND substr(datum, 1, 7) <= ? GROUP BY ym, konto",
        (f"{monat[:4]}-01-01", monat),
    ).fetchall()
    hat_daten = False
    vorzeichen = {k: v for k, _, _, v in BEREICHE}
    for r in rows:
        key = bereich(r["konto"])
        if key is None:
            continue
        betrag = r["saldo"] * vorzeichen[key]  # Erträge und Kosten jeweils positiv
        werte[key][1] += betrag
        if r["ym"] == monat:
            werte[key][0] += betrag
        hat_daten = True

    def z(key: str) -> Zeile:
        name = next(n for k, n, _, _ in BEREICHE if k == key)
        return Zeile(key, name, *werte[key])

    def summe(name, art, erklaerung, *teile):
        m = sum(v * werte[k][0] for k, v in teile)
        j = sum(v * werte[k][1] for k, v in teile)
        return Zeile(name.lower(), name, m, j, art, erklaerung)

    rohertrag = [("umsatz", 1), ("material", -1)]
    kosten = ["personal", "raum", "abschreibung", "sonstige"]
    betrieb = rohertrag + [(k, -1) for k in kosten] + [("sonst_ertrag", 1)]
    zeilen = [
        z("umsatz"),
        z("material"),
        summe("Rohertrag", "zwischen", "Umsatz minus Material/Wareneinsatz", *rohertrag),
        *[z(k) for k in kosten],
        summe("Gesamtkosten", "zwischen", "Personal, Raum, Abschreibungen und sonstige Kosten",
              *[(k, 1) for k in kosten]),
    ]
    if werte["sonst_ertrag"] != [0, 0]:
        zeilen.append(z("sonst_ertrag"))
    zeilen.append(summe("Betriebsergebnis", "zwischen", "Rohertrag minus Gesamtkosten", *betrieb))
    if werte["neutral"] != [0, 0]:
        zeilen.append(z("neutral"))
    zeilen.append(summe("Ergebnis", "ergebnis", "vor Ertragsteuern (Körperschaft- und Gewerbesteuer)",
                        *betrieb, ("neutral", 1)))
    return Bwa(monat=monat, zeilen=zeilen, hat_daten=hat_daten)


def anteil(teil: int, umsatz: int) -> str:
    """Anteil am Umsatz in Prozent, deutsch formatiert, oder leer."""
    if not umsatz:
        return ""
    return f"{teil / umsatz * 100:.1f} %".replace(".", ",")
