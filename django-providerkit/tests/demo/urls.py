from django.urls import path

from . import views

urlpatterns = [
    path("countries.json", views.countries_json, name="demo_countries_json"),
    path(
        "alphabets/<slug:language>.json", views.alphabet_json, name="demo_alphabet_json"
    ),
]
