from django.conf import settings
from django.http import HttpResponseForbidden, JsonResponse

from django_providerkit.models import ProviderkitModel


def list_providers(request):
    if not getattr(settings, "PROVIDERKIT_PROVIDERVIEW", True):
        return HttpResponseForbidden("This feature is not enabled.")
    user = getattr(request, "user", None)
    if getattr(settings, "PROVIDERKIT_PROVIDERVIEW_AUTH", True) and not getattr(
        user, "is_authenticated", False
    ):
        return HttpResponseForbidden("You do not have permission to access this page.")

    qs = ProviderkitModel.objects.all()
    data = [
        {"name": q.name, "display_name": q.display_name, "description": q.description}
        for q in qs
    ]
    return JsonResponse(data, safe=False)
