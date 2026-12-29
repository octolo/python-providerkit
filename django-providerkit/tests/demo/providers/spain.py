from .base import AlphabetProvider


class SpainAlphabetProvider(AlphabetProvider):
    name = "spain_alphabet"
    display_name = "Spain alphabet"
    description = "Spanish alphabet, computed locally"
    country_code = "ES"
    country = "Spain"
    language = "Spanish"

    def get_alphabet(self) -> list[str]:
        letters = [chr(code) for code in range(ord("A"), ord("Z") + 1)]
        return letters[:14] + ["Ñ"] + letters[14:]
