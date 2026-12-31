"""The files deposited to replace the sources that cannot be reached."""

from __future__ import annotations

import logging
from pathlib import PurePath
from typing import Any
from uuid import uuid4

from django.core.files.storage import InvalidStorageError, default_storage, storages
from django.db import models, transaction
from django.utils.text import get_valid_filename
from django.utils.translation import gettext_lazy as _
from providerkit import DepositedFile

from .audit import AuditedModel

logger = logging.getLogger(__name__)
STORAGE = "providerkit_fallbacks"


def fallback_storage():
    """The storage chosen by the project for these files, or the default one."""
    try:
        return storages[STORAGE]
    except InvalidStorageError:
        if STORAGE in storages.backends:
            raise
        return default_storage


def fallback_path(instance: FallbackFile, filename: str) -> str:
    """Where to store a file. Never the place of another one, of any provider."""
    folders = (
        get_valid_filename(instance.provider),
        get_valid_filename(instance.means),
        uuid4().hex,
    )
    return "/".join(("providerkit", "fallbacks", *folders, PurePath(filename).name))


class FallbackFile(AuditedModel):
    """The file that a provider can use, for one of its means of fallback."""

    provider: models.CharField = models.CharField(_("provider"), max_length=255)
    means: models.CharField = models.CharField(_("means"), max_length=255)
    file: models.FileField = models.FileField(
        _("file"), upload_to=fallback_path, storage=fallback_storage, max_length=500
    )
    origin: models.CharField = models.CharField(_("origin"), max_length=300)
    day: models.DateField = models.DateField(_("day"))

    class Meta:
        app_label = "django_providerkit"
        verbose_name = _("fallback file")
        verbose_name_plural = _("fallback files")
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "means"], name="providerkit_one_fallback_file"
            )
        ]

    def __str__(self) -> str:
        return f"{self.provider}: {self.origin}"


def deposited_file(provider: Any, name: str) -> DepositedFile | None:
    """The file deposited for a provider, in the form that ProviderKit expects."""
    row = FallbackFile.objects.filter(provider=provider.name, means=name).first()
    if row is None:
        return None
    if not row.file.storage.exists(row.file.name):
        # The provider can still try its other means.
        logger.warning("The fallback file of %s is missing: %s", row, row.file.name)
        return None
    return DepositedFile(
        lambda: row.file.storage.open(row.file.name), row.origin, row.day
    )


def deposit_file(provider: Any, name: str, file: Any, origin: str, day: Any) -> None:
    """Record ``file`` for a provider. It replaces the one that was there."""
    with transaction.atomic():
        # Two people can deposit the first file at the same time.
        row, _created = FallbackFile.objects.select_for_update().get_or_create(
            provider=provider.name,
            means=name,
            defaults={"origin": origin, "day": day},
        )
        former = row.file.name
        row.file, row.origin, row.day = file, origin, day
        row.save()
        # A storage can choose the name itself, for example from the content.
        if former and former != row.file.name:
            storage = row.file.storage
            # The former file stays if the new one could not be recorded.
            transaction.on_commit(lambda: storage.delete(former))
