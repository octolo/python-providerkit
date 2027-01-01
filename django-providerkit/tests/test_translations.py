import gettext
from pathlib import Path

import django_providerkit
from django.utils.translation import gettext as translate
from django.utils.translation import override
from django_providerkit.models.define import FIELDS_PROVIDERKIT
from django_providerkit.sources import ApiRule
from providerkit import PROVIDERKIT_FIELDS_SERVICES

FOLDER = Path(django_providerkit.__file__).parent / "locale" / "fr" / "LC_MESSAGES"


def _catalog():
    with (FOLDER / "django.mo").open("rb") as compiled:
        return gettext.GNUTranslations(compiled)._catalog


def test_english_is_the_default_and_french_is_available():
    label = ApiRule._meta.verbose_name

    assert str(label) == "rule"
    with override("fr"):
        assert str(label) == "règle"
        assert translate("Key in a header") == "Clé dans un en-tête"


def test_the_labels_of_providerkit_are_translated():
    catalog = _catalog()

    for field in [*FIELDS_PROVIDERKIT.values(), *PROVIDERKIT_FIELDS_SERVICES.values()]:
        assert field["label"] in catalog
        assert field["description"] in catalog


def test_every_text_has_a_compiled_translation():
    source = (FOLDER / "django.po").read_text(encoding="utf-8")
    texts = source.split("\n\n")[1:]
    plurals = sum("msgid_plural" in text for text in texts)

    for text in texts:
        assert 'msgstr ""' not in text.splitlines(), text
        assert "#, fuzzy" not in text, text
    # A text with a plural has one entry for each of the three French forms.
    assert len(_catalog()) == len(texts) + 2 * plurals + 1
