from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django_boosted import AuditMixin, AuditUserField


class AuditField(AuditUserField):
    """Who saved the row: by default the key of the user alone, not their name.

    Migrations see a plain ``CharField``. Otherwise they would hold the ``DJANGO_BOOSTED_AUDIT_*``
    settings, and a project that changes one would have to migrate this package.
    """

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "format_fields",
            getattr(settings, "DJANGO_BOOSTED_AUDIT_USER_FORMAT_FIELDS", ("pk",)),
        )
        kwargs.setdefault(
            "separator", getattr(settings, "DJANGO_BOOSTED_AUDIT_USER_SEPARATOR", "_")
        )
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        options = {"max_length": 255, "null": True, "blank": True, "editable": False}
        return self.name, "django.db.models.CharField", [], options


class AuditedModel(AuditMixin):
    """``AuditMixin`` for a package that ships its migrations."""

    created_by = AuditField(verbose_name=_("created by"), mode="created")
    updated_by = AuditField(verbose_name=_("updated by"), mode="updated")

    class Meta:
        abstract = True
