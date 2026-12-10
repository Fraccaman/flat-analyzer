"""Reading listing facts out of free ad text (Italian first; German / French where cheap).

Portals with structured data (homegate, flatfox) only need `FURNISHED_RE` on
the title. Classifieds such as tutti.ch give little more than a title, a
price and a description, so the rest is read here:

- `split_charges`: whether the advertised rent includes utilities;
- `text_flags`: balcony, elevator, parking, pets, furnished, floor;
- `fix_half_room`: "3½ locali" entered as 3 rooms;
- `not_a_flat`: offices, rooms, shops, buildings filed as flats;
- `is_takeover`: lease takeovers ("subentrante");
- `has_street` / `names_abroad`: how precisely an address locates the flat.

Every function is pure and returns None for "not stated".
"""

from __future__ import annotations

import re
from typing import Optional

FURNISHED_RE = re.compile(r"arredat|ammobiliat|furnish|möbliert|moebliert|meubl", re.I)
TAKEOVER_RE = re.compile(r"subentr|nachmieter|nachfolgemieter", re.I)

# --------------------------------------------------------------------------- amounts

_NUM = r"(\d{1,3}(?:['’]\d{3})+|\d{2,5})(?:[.,]\d{2}(?!\d))?"
_CUR = r"(?:fr\.?|chf|sfr\.?)"
_CHARGES = r"(?:spese|oneri|costi accessori|nebenkosten|nk\b|charges)"
# "1200 + 100 spese", "fr. 1200.- + fr. 150.- acconto spese"
PLUS_CHARGES_RE = re.compile(
    r"\+\s*" + _CUR + r"?\s*" + _NUM + r"\s*(?:\.-|\.–|-)?\s*" + _CUR + r"?\s*"
    r"(?:di\s+|per\s+(?:le\s+)?)?(?:acconto\s+|anticipo\s+)?" + _CHARGES,
    re.I,
)
# "Spese accessorie: CHF 200.- mensili", "Acconto spese 180.- al mese", "Spese: CHF 250/mese".
# Group 1 is the text between the word and the amount ("incluse" there disqualifies it).
CHARGES_LINE_RE = re.compile(
    r"(?:acconto\s+|anticipo\s+)?(?:spese|oneri|nebenkosten)\b([^\n\d]{0,40}?)" + _CUR + r"?\s*" + _NUM
    + r"(?=\s*(?:\.-|\.–|-|/|\.|chf|fr|al mese|mensil|$))",
    re.I | re.M,
)
_INCLUDED_RE = re.compile(r"inclus|compres|inbegriffen", re.I)
_TOTAL = r"total[ei]?\b[^\n\d]{0,30}" + _CUR + r"?\s*"
AMOUNT_RE = re.compile(r"(?<![\d.,])\d{1,3}(?:['’]\d{3})+|(?<![\d.,'’])\d+")
MIN_CHARGES, MAX_CHARGES_SHARE = 20, 0.6


def _amount(s: str) -> float:
    return float(re.sub(r"['’]", "", s))


def amounts(text: str) -> set[int]:
    """Whole amounts written in `text` ("1'400", "1400.-", "1'300,00" -> 1400, 1400, 1300)."""
    return {int(re.sub(r"['’]", "", m)) for m in AMOUNT_RE.findall(text or "")}


def stated_charges(text: str) -> Optional[float]:
    """Monthly utilities stated in `text`, or None."""
    m = PLUS_CHARGES_RE.search(text or "")
    if m:
        return _amount(m.group(1))
    for m in CHARGES_LINE_RE.finditer(text or ""):
        if not _INCLUDED_RE.search(m.group(1)):
            return _amount(m.group(2))
    return None


def split_charges(text: str, price: Optional[float]) -> tuple[Optional[float], Optional[float]]:
    """(gross, net) rent from the advertised `price` and the ad text.

    When the text states charges C (20 <= C <= 60% of the price):
    - the text also states price - C (the rent): the price is the gross rent;
    - the text states the price itself: it is the net rent and gross = price + C,
      unless the text calls it the total;
    - neither: unknown, the price is kept as the gross rent.
    Without stated charges the price is the gross rent."""
    if price is None:
        return None, None
    charges = stated_charges(text)
    if charges is None or not (MIN_CHARGES <= charges <= MAX_CHARGES_SHARE * price):
        return price, None
    written = amounts(text)
    if round(price - charges) in written:  # "450 + 130 spese" advertised as 580
        return price, price - charges
    if round(price) not in written:  # can't tell which one the price is
        return price, None
    p = int(price)
    as_total = _TOTAL + "(?:" + re.escape(f"{p:,}".replace(",", "'")) + "|" + str(p) + r")\b"
    if re.search(as_total, text, re.I):
        return price, price - charges
    return price + charges, price


# --------------------------------------------------------------------------- features

BALCONY_RE = re.compile(r"balcon|terrazz|loggia|veranda|balkon|terrass", re.I)
NO_ELEVATOR_RE = re.compile(
    r"senza ascensore|non c'è (?:l')?ascensore|no ascensore|ohne lift|kein lift|ohne aufzug", re.I)
ELEVATOR_RE = re.compile(r"ascensor|\blift\b|aufzug|ascenseur", re.I)
PARKING_RE = re.compile(
    r"posteggi|posto auto|posti auto|parcheggi|garage|autorimessa|box auto|parkplatz|einstellhalle", re.I)
# "posteggi comunali nelle vicinanze": parking nearby, not the flat's
PUBLIC_PARKING_RE = re.compile(r"comunal|pubblic|vicinanz|in zona|strada", re.I)
PETS_NO_RE = re.compile(r"(?:no|niente|senza)\s+animali|animali\s+non\s+(?:ammessi|accettati)|keine haustiere", re.I)
PETS_YES_RE = re.compile(r"animali\s+(?:domestici\s+)?(?:ammessi|benvenuti|accettati)|haustiere erlaubt", re.I)
# "appartamento arredato", "completamente arredato"; not "cucina arredata" (a fitted kitchen)
BODY_FURNISHED_RE = re.compile(
    r"(?<!non )(?:\b(?:appartamento|monolocale|bilocale|trilocale|locali|studio)\s+"
    r"(?:completamente\s+|interamente\s+|totalmente\s+)?(?:arredato|ammobiliato)|"
    r"\b(?:completamente|interamente|totalmente)\s+(?:arredato|ammobiliato)|\bmöbliert|\bmeublé)",
    re.I,
)
GROUND_FLOOR_RE = re.compile(r"piano terra|pianterreno|piano rialzato|erdgeschoss", re.I)
FLOOR_RE = re.compile(
    r"\b(?:al\s+)?(\d{1,2})\s*(?:°|º|o\b)?\s*piano\b|\bpiano\s+(\d{1,2})\b|\b(\d{1,2})\.\s*(?:og|stock)\b", re.I)
MAX_FLOOR = 30


def _tristate(text: str, yes: re.Pattern, no: Optional[re.Pattern] = None) -> Optional[bool]:
    if no is not None and no.search(text):
        return False
    return True if yes.search(text) else None


def _floor(text: str) -> Optional[int]:
    if GROUND_FLOOR_RE.search(text):
        return 0
    m = FLOOR_RE.search(text)
    if not m:
        return None
    v = int(next(g for g in m.groups() if g))
    return v if v <= MAX_FLOOR else None


def _parking(text: str) -> Optional[bool]:
    for m in PARKING_RE.finditer(text):
        if not PUBLIC_PARKING_RE.search(text[m.end():m.end() + 30]):
            return True
    return None


def text_flags(title: str, body: str) -> dict:
    """Listing fields read from the title and description (None = not stated)."""
    title, body = title or "", body or ""
    text = f"{title}\n{body}"
    return {
        "has_balcony": _tristate(text, BALCONY_RE),
        "has_elevator": _tristate(text, ELEVATOR_RE, NO_ELEVATOR_RE),
        "has_parking": _parking(text),
        "pets_allowed": _tristate(text, PETS_YES_RE, PETS_NO_RE),
        "is_furnished": bool(FURNISHED_RE.search(title) or BODY_FURNISHED_RE.search(body)),
        "floor": _floor(text),
    }


def is_takeover(text: str) -> bool:
    return bool(TAKEOVER_RE.search(text or ""))


# --------------------------------------------------------------------------- rooms / kind

# "3.5 locali", "3,5 loc.", "3½-Zimmer"
HALF_ROOMS_RE = re.compile(
    r"\b(\d{1,2})\s*(?:[.,]5|½)\s*-?\s*(?:locali|loc\b|zimmer|zi\b|pièces|pieces|rooms)", re.I)


def fix_half_room(rooms: Optional[float], title: str) -> Optional[float]:
    """X -> X.5 when the title says "X.5 locali" (the seller entered only the whole part)."""
    if rooms is None or not float(rooms).is_integer():
        return rooms
    m = HALF_ROOMS_RE.search(title or "")
    return rooms + 0.5 if m and int(m.group(1)) == int(rooms) else rooms


ROOM_COUNT_RE = re.compile(
    r"\b\d\s*(?:[.,]5|½|1/2)|\b\d\s*-?\s*(?:locali|locale|loc\b|zimmer|pièces|camere)|"
    r"(?:locali|loc\.?)\s*\d|local[ei] e mezzo",
    re.I,
)
FLAT_WORD_RE = re.compile(
    r"appartament|\bapp\.|\bappt\.|wohnung|monolocale|bilocale|trilocale|quadrilocale|attico|attica|"
    r"mansarda|\bloft\b|duplex|penthouse",
    re.I,
)
NON_FLAT_WORD_RE = re.compile(
    r"\blocal[ei]\s+(?:hobby|indipendent|commercial|ad uso|per deposito|con cucina professionale)|hobby|"
    r"\bchiosco|\bnegozio|\bmagazzino|\bterreno\b|\bristorante\b|\blaboratorio\b|\bgrotto\b|\bcamere\b",
    re.I,
)
# Offices, rooms and income buildings, whatever else the title says.
NEVER_A_FLAT_RE = re.compile(
    r"\buffic(?:io|i)\b|palazzin[ae]\s+a\s+reddito|cerc(?:hiamo|asi|o)\s+locale|camere in affitto", re.I)
# A whole building for sale: the title starts with it ("Nuova palazzina di 4 appartamenti").
BUILDING_RE = re.compile(r"^\W*(?:nuov[ao]\s+(?:prezzo\s+)?)?(?:palazzin[ae]|stabile)\b", re.I)


def not_a_flat(title: str) -> bool:
    """The title is of an ad filed as a flat that is not one: an office, rooms or
    an income building; a building with no room count; or a non-flat word with
    no flat word ("3.5 locali con locale hobby" is a flat). Parking-only ads are
    left to the price bounds of flatprice.analysis.clean."""
    title = title or ""
    if NEVER_A_FLAT_RE.search(title):
        return True
    rooms = bool(ROOM_COUNT_RE.search(title))
    if BUILDING_RE.search(title) and not rooms:
        return True
    return bool(NON_FLAT_WORD_RE.search(title)) and not rooms and not FLAT_WORD_RE.search(title)


# --------------------------------------------------------------------------- location

STREET_RE = re.compile(
    r"\d|\b(?:via|viale|vicolo|strada|stradone|piazza|piazzale|piazzetta|corso|contrada|salita|riva|"
    r"lungolago|sentiero|str|strasse|weg|gasse|platz|route|chemin|rue|avenue)\b",
    re.I,
)
# Italian provinces next to Ticino, "Italia"; Mesolcina (GR) places that agencies
# in Ticino advertise.
ABROAD_RE = re.compile(
    r"\((?:co|va|so|vb)\)|(?<!via )(?<!viale )(?<!corso )(?<!piazza )(?<!strada )\bital(?:ia|y|ien|ie)\b|"
    r"\b(?:soazza|mesocco|lostallo|grono|san vittore)\b",
    re.I,
)


# "Via Massagno 26" is a street in Lugano: the place in a street name says nothing
# about where the flat is.
STREET_NAME_RE = re.compile(
    r"\b(?:via|viale|vicolo|strada|stradone|piazza|piazzale|piazzetta|corso|contrada|salita|riva|"
    r"lungolago)\s+(?:(?:al|alla|ai|del|della|dei|delle|di|da|san|santa|sant)\s+|[a-z]'|[a-z]’)?[\w’'-]+",
    re.I,
)


def without_street_names(text: str) -> str:
    return STREET_NAME_RE.sub(" ", text or "")


def has_street(address: str) -> bool:
    """The address names a street (or a house number), so a point geocoded from it
    is the building's, not a postcode centroid."""
    return bool(STREET_RE.search(address or ""))


def names_abroad(text: str) -> bool:
    """The text places the flat outside Ticino (Italy, Mesolcina)."""
    return bool(ABROAD_RE.search(text or ""))
