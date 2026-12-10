import pytest

from flatprice.portals import adtext
from flatprice.portals.adtext import (
    amounts,
    fix_half_room,
    has_street,
    is_takeover,
    names_abroad,
    not_a_flat,
    split_charges,
    stated_charges,
    text_flags,
)


@pytest.mark.parametrize("body,price,expected", [
    ("Affitto mensile Fr. 1'600 + Fr. 250.00 acconto spese.", 1600, (1850, 1600)),
    ("Pigione netta: CHF 1150.-\nAcconto spese: CHF 180.-/mese", 1150, (1330, 1150)),
    ("Affitto: CHF 1'300/mese\n\tSpese accessorie: CHF 200/mese", 1300, (1500, 1300)),
    # advertised with charges included: the text states the net rent
    ("Affitto mensile CHF 450.00 + 130.00 acconto spese", 580, (580, 450)),
    ("Affitto: fr. 970.00, spese Fr. 80.-.", 1050, (1050, 970)),
    # stated as the total
    ("Affitto 1'200\nSpese 150\nTotale mensile CHF 1'350", 1350, (1350, 1200)),
    # charges stated, but neither the price nor price - charges: unknown
    ("Spese accessorie CHF 250.- al mese", 2900, (2900, None)),
    ("Spese accessorie: CHF comprese", 1350, (1350, None)),
    ("Prezzo: CHF 795 al mese, spese, Wi-Fi e pulizie inclusi.", 795, (795, None)),
    ("Bel appartamento luminoso.", 1500, (1500, None)),
    ("1200 + 5000 spese", 1200, (1200, None)),  # implausible charges
    ("", None, (None, None)),
])
def test_split_charges(body, price, expected):
    assert split_charges(body, price) == expected


def test_stated_charges():
    assert stated_charges("1200 + 100 spese") == 100
    assert stated_charges("Spese accessorie incluse: CHF 150") is None
    assert stated_charges("Spese: CHF 1'250/mese") == 1250


def test_amounts():
    assert amounts("CHF 1'400.- e 1'300,00 poi 450.00 e 2'350.50") == {1400, 1300, 450, 2350}
    assert amounts("") == set()


def test_text_flags():
    f = text_flags("Bel 3.5 locali", "Ampio balcone, ascensore, posto auto coperto. Animali ammessi. 3° piano")
    assert f == {"has_balcony": True, "has_elevator": True, "has_parking": True, "pets_allowed": True,
                 "is_furnished": False, "floor": 3}
    f = text_flags("Monolocale", "2° piano senza ascensore. Posteggi comunali nelle vicinanze. No animali.")
    assert f["has_elevator"] is False and f["has_parking"] is None and f["pets_allowed"] is False
    assert f["has_balcony"] is None and f["floor"] == 2
    assert text_flags("Appartamento arredato", "")["is_furnished"]
    assert text_flags("x", "Appartamento completamente arredato al piano terra")["is_furnished"]
    assert text_flags("x", "Appartamento completamente arredato")["floor"] is None
    assert not text_flags("x", "cucina arredata, appartamento non arredato")["is_furnished"]
    assert text_flags("x", "al piano terra")["floor"] == 0
    assert text_flags(None, None)["floor"] is None


def test_fix_half_room():
    assert fix_half_room(3.0, "Bellinzona: 3½ locali") == 3.5
    assert fix_half_room(2.0, "2,5 loc. centro") == 2.5
    assert fix_half_room(3.0, "3.5-Zimmer-Wohnung") == 3.5
    assert fix_half_room(4.0, "3.5 locali") == 4.0  # different flat size: keep the field
    assert fix_half_room(3.5, "3.5 locali") == 3.5
    assert fix_half_room(None, "3.5 locali") is None


@pytest.mark.parametrize("title,expected", [
    ("Locale hobby al -2 a Viganello", True),
    ("CHIOSCO CON OTTIMA RESA", True),
    ("Bellinzona palazzina a reddito", True),
    ("NUOVA PALAZZINA DI 4 APPARTAMENTI - MONTE CARASSO", True),
    ("UFFICIO 3 LOCALI CENTRALISSIMO A CHIASSO", True),
    ("Affitto camere per operai", True),
    ("Affittasi dal 01.04.2027 locale commerciale di 47.6 m² al PT", True),
    ("Appartamento rinnovato 3.5 con Locale Hobby 45m2 - 2 garage", False),
    ("Appartamento al 2 piano in palazzina di 6 appartamenti", False),
    ("PALAZZINA DI 4 APPARTAMENTI  AFFITTASI  3.5 LOCALI", False),
    ("1 locale piccolo ma carino, posto auto, 750.- tutto compreso", False),
    ("Un locale e mezzo", False),
    ("Locali 2,5 arredato e corredato uso temporaneo", False),
    ("3 camere, cucina abitabile e 2 bagni con doppi balconi", False),
    ("CHF 1900 + spese e garage  Lugano centro, arredato", False),
    ("Subentrante 3.5 +  1 posteggio 1'700 T.C.", False),
    ("", False),
])
def test_not_a_flat(title, expected):
    assert not_a_flat(title) is expected


def test_location_text():
    assert has_street("Via Rodree 8") and has_street("Strada Regina")
    assert has_street("General Guisan N 4,  Vacallo")
    assert not has_street("Soazza") and not has_street("") and not has_street("Maroggia")
    assert names_abroad("Carlazzo (CO), Italia") and names_abroad("PALAZZINA A SOAZZA")
    assert not names_abroad("Via Italia 3, Lugano") and not names_abroad("Corso Italia")
    assert not names_abroad("Lugano centro")


def test_without_street_names():
    assert adtext.without_street_names("Via Massagno 26, Lugano").split() == ["26,", "Lugano"]
    assert "Bellinzona" not in adtext.without_street_names("Viale Stazione, Via San Gottardo, Via Bellinzona 3")
    assert adtext.without_street_names("Appartamento a Bellinzona") == "Appartamento a Bellinzona"


def test_is_takeover():
    assert is_takeover("CERCASI SUBENTRANTE") and is_takeover("Nachmieter gesucht")
    assert not is_takeover("Libero da subito") and not is_takeover(None)


def test_furnished_re_shared():
    from flatprice.portals import flatfox, homegate

    assert flatfox.FURNISHED_RE is adtext.FURNISHED_RE is homegate.FURNISHED_RE
