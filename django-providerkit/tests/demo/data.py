"""Same records as the local demo providers, served as configured APIs."""

from .providers.countries import COUNTRIES
from .providers.france import FranceAlphabetProvider
from .providers.japan import JapanAlphabetProvider
from .providers.spain import SpainAlphabetProvider

ALPHABETS = {
    "french": FranceAlphabetProvider().get_alphabet(),
    "spanish": SpainAlphabetProvider().get_alphabet(),
    "japanese": JapanAlphabetProvider().get_alphabet(),
}


def country_rows():
    return [dict(country) for country in COUNTRIES]


def alphabet_rows(language):
    return [{"letter": letter} for letter in ALPHABETS[language]]
