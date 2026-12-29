from django.http import Http404, JsonResponse

from .data import ALPHABETS, alphabet_rows, country_rows


def countries_json(request):
    return JsonResponse(country_rows(), safe=False)


def alphabet_json(request, language):
    if language not in ALPHABETS:
        raise Http404
    return JsonResponse(alphabet_rows(language), safe=False)
