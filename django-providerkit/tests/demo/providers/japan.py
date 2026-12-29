from .base import AlphabetProvider


class JapanAlphabetProvider(AlphabetProvider):
    name = "japan_alphabet"
    display_name = "Japan alphabet"
    description = "Japanese hiragana, computed locally"
    country_code = "JP"
    country = "Japan"
    language = "Japanese"

    def get_alphabet(self) -> list[str]:
        return ["あ", "い", "う", "え", "お", "か", "き", "く", "け", "こ"]
