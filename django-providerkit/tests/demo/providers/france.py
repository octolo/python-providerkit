from .base import AlphabetProvider


class FranceAlphabetProvider(AlphabetProvider):
    name = "france_alphabet"
    display_name = "France alphabet"
    description = "French alphabet, computed locally"
    country_code = "FR"
    country = "France"
    language = "French"

    def get_alphabet(self) -> list[str]:
        letters = [chr(code) for code in range(ord("A"), ord("Z") + 1)]
        return letters + [
            "À",
            "Â",
            "Ç",
            "É",
            "È",
            "Ê",
            "Ë",
            "Î",
            "Ï",
            "Ô",
            "Ù",
            "Û",
            "Ü",
        ]
