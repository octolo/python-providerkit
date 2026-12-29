"""Configured APIs that return the same records as the local demo providers."""

DEMO_COUNTRIES = "demo-countries"
DEMO_ALPHABETS = {
    "French": "demo-french-alphabet",
    "Spanish": "demo-spanish-alphabet",
    "Japanese": "demo-japanese-alphabet",
}
ALPHABET_PATHS = {
    "demo-french-alphabet": "french",
    "demo-spanish-alphabet": "spanish",
    "demo-japanese-alphabet": "japanese",
}


def demo_sources(base_url):
    base = base_url.rstrip("/")
    sources = [
        _source(
            DEMO_COUNTRIES,
            "Demo countries",
            f"{base}/demo-data/countries.json",
            {"code": {"path": "code"}, "name": {"path": "name"}},
            "countries",
        )
    ]
    for code, language in ALPHABET_PATHS.items():
        sources.append(
            _source(
                code,
                f"Demo {language} alphabet",
                f"{base}/demo-data/alphabets/{language}.json",
                {"letter": {"path": "letter"}},
                "alphabet",
            )
        )
    return sources


def _source(name, display_name, url, fields, base):
    service, result, value = _service_for(fields)
    declared = {"fields": fields, "result": result}
    if value:
        declared["value"] = value
    return {
        "name": name,
        "display_name": display_name,
        "publisher": "Demo",
        "license": "Test data",
        "citation": "django-providerkit demo.",
        "base": base,
        "config": {"url": url, "fields": fields, "services": {service: declared}},
    }


def _service_for(fields):
    if set(fields) == {"letter"}:
        return "get_alphabet", "values", "letter"
    return "list_countries", "records", ""
