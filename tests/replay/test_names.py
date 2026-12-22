"""Tests for the names of the destinations, with cases from the real GTFS."""

import pytest

from peabiru.replay import names

FIXED = {
    # Accented first letter.
    "Jd. âNgela": "Jd. Ângela",
    "Metrô Pça. Da áRvore": "Metrô Pça. da Árvore",
    "Term. áGua Espraiada": "Term. Água Espraiada",
    # Prepositions.
    "Cem. Da Saudade": "Cem. da Saudade",
    "Freguesia Do Ó": "Freguesia do Ó",
    "Conj. Dos Bancários": "Conj. dos Bancários",
    "Jd. Vale Das Virtudes": "Jd. Vale das Virtudes",
    "Penha E Lapa": "Penha e Lapa",
    "da Lapa": "Da Lapa",
    "Lapa - Do Povo": "Lapa - Do Povo",
    "Lapa/do Povo": "Lapa/Do Povo",
    # Roman numerals.
    "Cid. Kemel Ii": "Cid. Kemel II",
    "Jd. João Xxiii/educ.": "Jd. João XXIII/Educ.",
    "Jd. Iv Centenário": "Jd. IV Centenário",
    "Jd. Paulo Vi": "Jd. Paulo VI",
    "Parada Xv De Novembro": "Parada XV de Novembro",
    "Sta. Etelvina Ii B6": "Sta. Etelvina II B6",
    "Setor Iib": "Setor IIB",
    # Hyphen, apostrophe, slash, parentheses and dot.
    "Divisa De Embu-guaçu": "Divisa de Embu-Guaçu",
    "Embu-Das-artes": "Embu-das-Artes",
    "Jd. Joana D'arc": "Jd. Joana D'Arc",
    "Est. Sto. Amaro/guido Caloi": "Est. Sto. Amaro/Guido Caloi",
    "Lapa (circular)": "Lapa (Circular)",
    "Vl.nova Cachoeirinha": "Vl. Nova Cachoeirinha",
    "Shop.d": "Shop. D",
    "E.t. Itaquera": "E. T. Itaquera",
    # Spaces.
    "Cid. D'abril ": "Cid. D'Abril",
    "  Metrô   Belém     ": "Metrô Belém",
    # Acronyms.
    "Aacd-servidor": "AACD-Servidor",
    "Circular Usp": "Circular USP",
    "Cptm D. Bosco": "CPTM D. Bosco",
    "Ceu Capão Redondo": "CEU Capão Redondo",
    "Shop. Sp Market": "Shop. SP Market",
}

RIGHT = [
    # Letters, not the conjunction.
    "Conj. A. E. Carvalho",
    "E. T. Itaquera",
    "Setor E",
    # They only look like a numeral.
    "Jd. Iva",
    "Vl. Mara",
    "Dib",
    "Via Mil",
    # Ordinals and codes.
    "Cid. D'Abril 3ª Gleba",
    "3a. Divisão",
    "P3",
    # Not in the list: written as words.
    "Metrô - Trianon - Masp",
    "Cohab José Bonifácio C",
    "Sesc Pompéia",
    # The first one is heaven, not the acronym.
    "Cantinho do Céu",
    # Spelling and abbreviations stay.
    "Pça Tito Pacheco",
    "Centro Paralimpico",
]


@pytest.mark.parametrize(("name", "expected"), FIXED.items())
def test_case_and_spaces_are_fixed(name, expected):
    assert names.tidy_name(name) == expected


@pytest.mark.parametrize("name", [*RIGHT, *FIXED.values()])
def test_a_right_name_stays(name):
    assert names.tidy_name(name) == name
