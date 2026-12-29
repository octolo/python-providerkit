import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from django_providerkit.sources import ApiSource


class Command(BaseCommand):
    help = "Create or replace the APIs described in JSON files. Their keys are kept."

    def add_arguments(self, parser):
        parser.add_argument("paths", nargs="+", type=Path)

    def handle(self, paths, **options):
        for path in paths:
            try:
                source = ApiSource.load(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, TypeError, ValueError, ValidationError) as error:
                reason = "; ".join(getattr(error, "messages", None) or [str(error)])
                raise CommandError(f"{path}: {reason}") from None
            self.stdout.write(f"{source.code}: {source}")
