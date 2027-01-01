from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import parse_qsl, urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models, transaction
from providerkit import ProviderBase
from providerkit.api import ApiProvider, Description, DescriptionError, provider_class
from providerkit.api.description import (
    KEY_NAMES,
    RESULTS,
    Argument,
    Field,
    Pagination,
    Rule,
    Service,
    _check_url,
    _placeholders,
)

from .audit import AuditedModel
from .secrets import decrypt, encrypt
from django.utils.translation import gettext_lazy as _

#: Entries that say what the source is, beside how to call it.
ABOUT = (
    "display_name", "publisher", "license", "license_url", "citation", "site_url",
    "documentation_url",
)  # fmt: skip
_KEY_NAMES = KEY_NAMES


class ApiSource(AuditedModel):
    """A web API: what it is, how to call it, and where its records are."""

    class Format(models.TextChoices):
        JSON = "json", "JSON"
        CSV = "csv", "CSV"
        XML = "xml", "XML"

    class Authentication(models.TextChoices):
        NONE = "none", _("No key")
        QUERY = "query", _("Key in a parameter")
        HEADER = "header", _("Key in a header")
        BEARER = "bearer", _("Bearer token")
        BASIC = "basic", _("User name and password")

    class Pagination(models.TextChoices):
        NONE = "none", _("One answer")
        PAGE = "page", _("Page number")
        OFFSET = "offset", _("Offset")
        CURSOR = "cursor", _("Cursor given by the answer")
        NEXT = "next", _("Address given by the answer")

    code: models.CharField = models.CharField(
        _("code"),
        max_length=80,
        unique=True,
        validators=[
            RegexValidator(
                r"^[a-z0-9]+(-[a-z0-9]+)*\Z", _("Use a form like my-source.")
            )
        ],
        help_text=_("Stable identifier, such as world-bank-population."),
    )
    display_name: models.CharField = models.CharField(_("name"), max_length=200)
    publisher: models.CharField = models.CharField(_("publisher"), max_length=200)
    license: models.CharField = models.CharField(
        _("license"), max_length=200, help_text=_("Conditions for using the data.")
    )
    license_url: models.URLField = models.URLField(
        _("license url"), max_length=500, blank=True
    )
    citation: models.CharField = models.CharField(
        _("citation"), max_length=300, help_text=_("Credit to show with the data.")
    )
    site_url: models.URLField = models.URLField(
        _("page for readers"),
        max_length=500,
        blank=True,
        help_text=_("Where to find the data again."),
    )
    documentation_url: models.URLField = models.URLField(
        _("documentation url"), max_length=500, blank=True
    )

    url: models.URLField = models.URLField(
        _("address"),
        max_length=500,
        help_text=_("Without the parameters listed below."),
    )
    format: models.CharField = models.CharField(
        _("format"), max_length=10, choices=Format, default=Format.JSON
    )
    delimiter: models.CharField = models.CharField(
        _("delimiter"), max_length=1, default=",", help_text=_("For CSV.")
    )
    encoding: models.CharField = models.CharField(
        _("encoding"), max_length=40, default="utf-8-sig", help_text=_("For CSV.")
    )
    records: models.CharField = models.CharField(
        _("path of the records"),
        max_length=200,
        blank=True,
        help_text=_(
            "Such as data.items. Empty if the answer is the list itself. Try the source to "
            "see what the answer holds."
        ),
    )
    pause: models.FloatField = models.FloatField(
        _("pause"),
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(60)],
        help_text=_("Seconds to wait between two requests."),
    )

    pagination_kind: models.CharField = models.CharField(
        _("pages"), max_length=10, choices=Pagination, default=Pagination.NONE
    )
    pagination_param: models.CharField = models.CharField(
        _("parameter"),
        max_length=100,
        blank=True,
        help_text=_("Holds the page, offset or cursor."),
    )
    pagination_start: models.PositiveIntegerField = models.PositiveIntegerField(
        _("first page or offset"), default=1
    )
    pagination_size_param: models.CharField = models.CharField(
        _("parameter of the size"), max_length=100, blank=True
    )
    pagination_size: models.PositiveIntegerField = models.PositiveIntegerField(
        _("records per page"), default=0
    )
    pagination_path: models.CharField = models.CharField(
        _("path of what follows"),
        max_length=200,
        blank=True,
        help_text=_("Where the answer gives the next cursor or address."),
    )
    pagination_total: models.CharField = models.CharField(
        _("path of the total"),
        max_length=200,
        blank=True,
        help_text=_(
            "Where the answer gives the number of pages, or of records with an offset. "
            "Without it, pages are asked for until one is empty."
        ),
    )
    base: models.CharField = models.CharField(
        _("base class"),
        max_length=80,
        blank=True,
        help_text=_(
            "A provider class registered by this project. Empty uses the API provider alone."
        ),
    )
    models: models.ManyToManyField = models.ManyToManyField(
        "contenttypes.ContentType",
        verbose_name=_("models"),
        blank=True,
        related_name="apis",
        help_text=_("Models that can use this API."),
    )

    class Meta:
        verbose_name = _("API")
        verbose_name_plural = _("APIs")
        ordering = ["code"]

    def __str__(self):
        return self.display_name

    def clean(self):
        super().clean()
        bases = _bases()
        if self.base and self.base not in bases:
            raise ValidationError(
                {"base": _("Choose a base class registered by this project.")}
            )
        try:
            Description.load(self._config_to_validate())
        except DescriptionError as error:
            field = error.where.replace(".", "_")
            known = {item.name for item in self._meta.fields}
            raise ValidationError(
                {field if field in known else "__all__": str(error)}
            ) from None

    def _config_to_validate(self):
        config = self._own_config()
        if self.pk:
            given = list(self.parameters.all())
            config["params"] = {
                item.name: item.value for item in given if item.kind == "param"
            }
            config["headers"] = {
                item.name: item.value for item in given if item.kind == "header"
            }
        return config

    def validate_related(self):
        """Check the full description once parameters, services and accounts are saved."""
        try:
            Description.load(self.get_config())
        except DescriptionError as error:
            raise ValidationError(str(error)) from None

    def _own_config(self):
        return {
            "url": self.url,
            "format": self.format,
            "delimiter": self.delimiter,
            "encoding": self.encoding,
            "records": self.records,
            "pause": self.pause,
            "auth": self._auth_config(),
            "pagination": {
                name: getattr(self, f"pagination_{name}")
                for name in (
                    "kind",
                    "param",
                    "start",
                    "size_param",
                    "size",
                    "path",
                    "total",
                )
            },
        }

    def get_config(self):
        """The description of the API. It never holds the key."""
        given = list(self.parameters.all())
        config = self._own_config() | {
            "params": {item.name: item.value for item in given if item.kind == "param"},
            "headers": {
                item.name: item.value for item in given if item.kind == "header"
            },
            "fields": {item.name: item.get_config() for item in self.fields.all()},
            "rules": [item.get_config() for item in self.rules.all()],
        }
        if self.pk and self.services.exists():
            config["services"] = {
                service.name: service.get_config() for service in self.services.all()
            }
        return config

    def get_digest(self):
        """Changes with anything that can change the records."""
        text = json.dumps(
            {"base": self.base, "config": self.get_config()}, sort_keys=True
        )
        return hashlib.sha256(text.encode()).hexdigest()

    def _auth_config(self):
        account = self.default_account()
        if account is None:
            return {"kind": self.Authentication.NONE, "name": ""}
        return {"kind": account.auth_kind, "name": account.auth_name}

    def default_account(self):
        """The account used when a call does not name one."""
        if not self.pk:
            return None
        return self.accounts.filter(is_default=True).first()

    def ordered_accounts(self):
        """Default account first, then the others by name."""
        if not self.pk:
            return []
        accounts = list(self.accounts.all())
        accounts.sort(key=lambda item: (not item.is_default, item.name))
        return accounts

    def get_provider(self, account=None):
        """The provider to call. Raises ``SecretError`` if the key has to be typed again.

        ``account`` is an account, its name, or nothing for the default account.
        A second account is the configuration slot ``2``, chosen as ``{code}_2``.
        """
        accounts = self.ordered_accounts()
        if isinstance(account, str):
            account = self.accounts.get(name=account)
        elif account is None:
            account = self.default_account()
        provider = self.provider_type()(
            name=self.code,
            config=self.get_config(),
            secret="",
            trusted_hosts=frozenset(
                getattr(settings, "PROVIDERKIT_API_TRUSTED_HOSTS", ())
            ),
            hooks=_hooks(),
            **{name: getattr(self, name) for name in ABOUT},
        )
        self._bind_accounts(provider, accounts)
        if account is not None:
            if account in accounts:
                provider.use_config_index(accounts.index(account) + 1)
            else:
                self._use_account(provider, account)
        elif accounts:
            provider.secret = ""
            provider.configure({"auth": {"kind": self.Authentication.NONE, "name": ""}})
        return provider

    def provider_type(self):
        """``ApiProvider``, or the registered base class chosen for this API."""
        if not self.base:
            return ApiProvider
        path = _bases().get(self.base)
        if not path:
            raise ValidationError(
                {"base": _("Choose a base class registered by this project.")}
            )
        from django.utils.module_loading import import_string

        return provider_class(import_string(path))

    def _bind_accounts(self, provider, accounts):
        if not accounts:
            return
        source = self

        def indexes():
            return list(range(1, len(accounts) + 1))

        def use(index):
            ProviderBase.use_config_index(provider, index)
            source._use_account(provider, accounts[index - 1])

        provider.get_config_indexes = indexes
        provider.use_config_index = use

    def _use_account(self, provider, account):
        provider.secret = account.secret_for(self.url)
        provider.configure(
            {"auth": {"kind": account.auth_kind, "name": account.auth_name}},
        )

    def export(self):
        """Everything but the key, for ``load``."""
        about = {name: getattr(self, name) for name in ABOUT}
        data = {"name": self.code, **about, "config": self.get_config()}
        if self.base:
            data["base"] = self.base
        return data

    @classmethod
    def load(cls, data):
        """Create the source that ``data`` describes, or replace the one with its name.

        Its accounts are kept. Raises ``ValidationError``.
        """
        if not isinstance(data, dict):
            raise ValidationError(_("The description must be an object."))
        if unknown := sorted(set(data) - {"name", "config", "base", *ABOUT}):
            raise ValidationError(
                _("Unknown entries: %(names)s.") % {"names": ", ".join(unknown)}
            )
        try:
            api = Description.load(data.get("config") or {})
        except DescriptionError as error:
            raise ValidationError(str(error)) from None
        source = cls.objects.filter(code=data.get("name")).first() or cls(
            code=data.get("name")
        )
        for name in ABOUT:
            setattr(source, name, data.get(name, ""))
        source.base = data.get("base", "")
        for name in ("url", "format", "delimiter", "encoding", "records", "pause"):
            setattr(source, name, getattr(api, name))
        for name, value in vars(api.pagination).items():
            setattr(source, f"pagination_{name}", value)
        parts = [
            *(
                ApiParameter(kind="param", name=k, value=v)
                for k, v in api.params.items()
            ),
            *(
                ApiParameter(kind="header", name=k, value=v)
                for k, v in api.headers.items()
            ),
            *(ApiField.build(name, field) for name, field in api.fields.items()),
            *(ApiRule(**vars(rule)) for rule in api.rules),
        ]
        with transaction.atomic():
            source.full_clean()
            source.save()
            source._store_auth(api.auth)
            for related in (source.parameters, source.fields, source.rules):
                related.all().delete()
            for part in parts:
                part.source = source
                part.full_clean()
                part.save()
            source.services.all().delete()
            for service in api.services.values():
                ApiService.store(source, service)
            source.validate_related()
        return cls.objects.get(pk=source.pk)

    def _store_auth(self, auth):
        """Keep the accounts. Update how the default account sends its key."""
        account = self.default_account()
        if account is None:
            if auth.kind == self.Authentication.NONE:
                return
            account = ApiAccount(source=self, name="Default", is_default=True)
        account.auth_kind = auth.kind
        account.auth_name = auth.name
        account.full_clean()
        account.save()


class ApiAccount(AuditedModel):
    """One account that can call an API. The key stays on the account."""

    source: models.ForeignKey = models.ForeignKey(
        ApiSource,
        verbose_name=_("source"),
        on_delete=models.CASCADE,
        related_name="accounts",
    )
    name: models.CharField = models.CharField(_("name"), max_length=100)
    auth_kind: models.CharField = models.CharField(
        _("how to send the key"),
        max_length=10,
        choices=ApiSource.Authentication,
        default=ApiSource.Authentication.NONE,
    )
    auth_name: models.CharField = models.CharField(
        _("name of the parameter or header"), max_length=100, blank=True
    )
    encrypted_secret: models.TextField = models.TextField(
        _("encrypted secret"), blank=True, editable=False
    )
    is_default: models.BooleanField = models.BooleanField(
        _("default account"),
        default=False,
        help_text=_("Used when a call does not choose an account."),
    )

    class Meta:
        verbose_name = _("account")
        verbose_name_plural = _("accounts")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        try:
            Description.load(
                {
                    "url": "https://example.org",
                    "auth": {"kind": self.auth_kind, "name": self.auth_name},
                }
            )
        except DescriptionError as error:
            field = "auth_name" if error.where.endswith(".name") else "auth_kind"
            raise ValidationError({field: error.message}) from None

    @property
    def has_secret(self):
        return bool(self.encrypted_secret)

    def set_secret(self, secret):
        """Keep the key for the site of the API. An empty text forgets it."""
        self.encrypted_secret = encrypt(secret, self.source.url) if secret else ""

    def secret_for(self, url):
        """The key, if this account sends one. Raises ``SecretError`` if it must be typed again."""
        if self.auth_kind == ApiSource.Authentication.NONE or not self.encrypted_secret:
            return ""
        return decrypt(self.encrypted_secret, url)

    def save(self, *args, **kwargs):
        if self.source_id and not self.source.accounts.exclude(pk=self.pk).exists():
            self.is_default = True
        super().save(*args, **kwargs)
        if self.is_default:
            self.source.accounts.exclude(pk=self.pk).update(is_default=False)


class ApiParameter(AuditedModel):
    class Kind(models.TextChoices):
        PARAM = "param", _("Parameter")
        HEADER = "header", _("Header")

    source: models.ForeignKey = models.ForeignKey(
        ApiSource,
        verbose_name=_("source"),
        on_delete=models.CASCADE,
        related_name="parameters",
    )
    kind: models.CharField = models.CharField(
        _("kind"), max_length=10, choices=Kind, default=Kind.PARAM
    )
    name: models.CharField = models.CharField(_("name"), max_length=100)
    value: models.CharField = models.CharField(_("value"), max_length=2000, blank=True)

    class Meta:
        verbose_name_plural = _("parameters")
        verbose_name = _("parameter")
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "kind", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.name.lower() in _KEY_NAMES:
            raise ValidationError(
                {"name": _("This looks like a key. Type it in the section of the key, where it is "
                "encrypted.")}
            )  # fmt: skip
        if (
            self.kind == self.Kind.PARAM
            and self.source_id
            and (account := self.source.default_account()) is not None
            and account.auth_kind == ApiSource.Authentication.QUERY
            and account.auth_name == self.name
        ):
            raise ValidationError(
                {"name": _("'%(name)s' already sends the key.") % {"name": self.name}}
            )
        if self.kind == self.Kind.HEADER:
            try:
                Description.load(
                    {"url": "https://example.org", "headers": {self.name: self.value}}
                )
            except DescriptionError as error:
                raise ValidationError(error.message) from None


def _parse_choices(text):
    choices = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, equals, value = line.partition("=")
        if not equals or not name.strip() or not value.strip():
            raise ValidationError(
                {
                    "choices": _("'%(line)s' must look like A = reported.")
                    % {"line": line.strip()}
                }
            )
        choices[name.strip()] = value.strip()
    return choices


class ApiField(AuditedModel):
    """One value to read from each record."""

    class Type(models.TextChoices):
        TEXT = "text", _("Text")
        INTEGER = "integer", _("Whole number")
        DECIMAL = "decimal", _("Number")
        DATE = "date", _("Date")

    class DecimalMark(models.TextChoices):
        POINT = ".", "1,234.5"
        COMMA = ",", "1.234,5"

    source: models.ForeignKey = models.ForeignKey(
        ApiSource,
        verbose_name=_("source"),
        on_delete=models.CASCADE,
        related_name="fields",
    )
    name: models.CharField = models.CharField(_("name"), max_length=100)
    path: models.CharField = models.CharField(
        _("path"),
        max_length=200,
        blank=True,
        help_text=_(
            "Such as country.id. ../ goes to the object around, / to the whole answer."
        ),
    )
    constant: models.CharField = models.CharField(
        _("constant"),
        max_length=500,
        blank=True,
        help_text=_("Instead of a path: the same text for every record."),
    )
    type: models.CharField = models.CharField(
        _("type"), max_length=10, choices=Type, default=Type.TEXT
    )
    choices: models.TextField = models.TextField(
        _("choices"),
        blank=True,
        help_text=_("One replacement per line, such as A = reported."),
    )
    date_format: models.CharField = models.CharField(
        _("date format"),
        max_length=40,
        blank=True,
        help_text=_("Such as %d/%m/%Y. Empty for 2026-12-31."),
    )
    decimal_mark: models.CharField = models.CharField(
        _("form of numbers"),
        max_length=1,
        choices=DecimalMark,
        default=DecimalMark.POINT,
    )
    multiplier: models.CharField = models.CharField(
        _("multiplier"),
        max_length=20,
        default="1",
        help_text=_("1000 for figures given in thousands."),
    )
    decimals: models.PositiveSmallIntegerField = models.PositiveSmallIntegerField(
        _("round to"),
        null=True,
        blank=True,
        help_text=_("Number of decimals. Empty to keep them all."),
    )
    required: models.BooleanField = models.BooleanField(
        _("required"),
        default=True,
        help_text=_("A record without this value is set aside."),
    )

    class Meta:
        verbose_name_plural = _("fields")
        verbose_name = _("field")
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        _parse_choices(self.choices)
        try:
            Field.load(self.get_config(), self.name or "field")
        except DescriptionError as error:
            raise ValidationError(str(error)) from None

    def get_config(self):
        names = (
            "path",
            "constant",
            "type",
            "date_format",
            "decimal_mark",
            "multiplier",
            "decimals",
        )
        return {name: getattr(self, name) for name in names} | {
            "choices": _parse_choices(self.choices),
            "required": self.required,
        }

    @classmethod
    def build(cls, name, field):
        values = dict(vars(field))
        values["choices"] = "\n".join(f"{k} = {v}" for k, v in field.choices.items())
        return cls(name=name, **values)


class ApiRule(AuditedModel):
    """A condition for using a record."""

    class Test(models.TextChoices):
        FILLED = "filled", _("has a value")
        EMPTY = "empty", _("is empty")
        EQUALS = "equals", _("is")
        DIFFERS = "differs", _("is not")
        ONE_OF = "one_of", _("is one of (a|b|c)")

    class Otherwise(models.TextChoices):
        SKIP = "skip", _("Skip the record")
        REJECT = "reject", _("Report a problem")

    source: models.ForeignKey = models.ForeignKey(
        ApiSource,
        verbose_name=_("source"),
        on_delete=models.CASCADE,
        related_name="rules",
    )
    path: models.CharField = models.CharField(_("path"), max_length=200)
    test: models.CharField = models.CharField(
        _("test"), max_length=10, choices=Test, default=Test.FILLED
    )
    value: models.CharField = models.CharField(_("value"), max_length=1000, blank=True)
    otherwise: models.CharField = models.CharField(
        _("otherwise"), max_length=10, choices=Otherwise, default=Otherwise.SKIP
    )

    class Meta:
        verbose_name_plural = _("rules")
        verbose_name = _("rule")
        ordering = ["id"]

    def __str__(self):
        return f"{self.path} {self.get_test_display()} {self.value}".strip()

    def clean(self):
        super().clean()
        try:
            Rule.load(self.get_config(), "rule")
        except DescriptionError as error:
            raise ValidationError(error.message) from None

    def get_config(self):
        return {
            name: getattr(self, name) for name in ("path", "test", "value", "otherwise")
        }


def _bases():
    """Import paths named by ``PROVIDERKIT_API_BASES``."""
    return getattr(settings, "PROVIDERKIT_API_BASES", {}) or {}


def _hooks():
    """Callables named by ``PROVIDERKIT_API_HOOKS``."""
    from django.utils.module_loading import import_string

    found = {}
    for name, path in getattr(settings, "PROVIDERKIT_API_HOOKS", {}).items():
        found[name] = import_string(path)
    return found


def _catalog():
    return getattr(settings, "PROVIDERKIT_API_SERVICES", None)


class ApiService(AuditedModel):
    """One service of an API: its address, its arguments, and where its data is."""

    class Result(models.TextChoices):
        RECORDS = "records", _("List of records")
        VALUES = "values", _("Values of one field")
        ONE = "one", _("One record")

    source: models.ForeignKey = models.ForeignKey(
        ApiSource,
        verbose_name=_("source"),
        on_delete=models.CASCADE,
        related_name="services",
    )
    name: models.CharField = models.CharField(_("name"), max_length=80)
    url: models.CharField = models.CharField(
        _("address"),
        max_length=500,
        blank=True,
        help_text=_(
            "Empty uses the address of the API. An argument is written {query}."
        ),
    )
    format: models.CharField = models.CharField(
        _("format"), max_length=10, choices=ApiSource.Format, blank=True
    )
    delimiter: models.CharField = models.CharField(
        _("delimiter"), max_length=1, blank=True
    )
    encoding: models.CharField = models.CharField(
        _("encoding"), max_length=40, blank=True
    )
    records: models.CharField = models.CharField(
        _("path of the records"), max_length=200, blank=True
    )
    pause: models.FloatField = models.FloatField(
        _("pause"),
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(60)],
    )
    pagination_kind: models.CharField = models.CharField(
        _("pages"), max_length=10, choices=ApiSource.Pagination, blank=True
    )
    pagination_param: models.CharField = models.CharField(
        _("parameter"), max_length=100, blank=True
    )
    pagination_start: models.PositiveIntegerField = models.PositiveIntegerField(
        _("first page or offset"), default=1
    )
    pagination_size_param: models.CharField = models.CharField(
        _("parameter of the size"), max_length=100, blank=True
    )
    pagination_size: models.PositiveIntegerField = models.PositiveIntegerField(
        _("records per page"), default=0
    )
    pagination_path: models.CharField = models.CharField(
        _("path of what follows"), max_length=200, blank=True
    )
    pagination_total: models.CharField = models.CharField(
        _("path of the total"), max_length=200, blank=True
    )
    result: models.CharField = models.CharField(
        _("result"), max_length=10, choices=Result, default=Result.RECORDS
    )
    value: models.CharField = models.CharField(
        _("value"),
        max_length=100,
        blank=True,
        help_text=_(
            "Field whose values are the result, when the result is those values."
        ),
    )
    hook: models.CharField = models.CharField(
        _("hook"),
        max_length=80,
        blank=True,
        help_text=_(
            "A hook registered by the project. Empty uses the address and the fields."
        ),
    )

    class Meta:
        verbose_name_plural = _("services")
        verbose_name = _("service")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]*", self.name or "")
            or self.name == "sample"
        ):
            raise ValidationError(
                {"name": _("Use a service name like list_countries.")}
            )
        catalog = _catalog()
        if catalog is not None and self.name not in catalog:
            raise ValidationError({"name": _("Choose a service of this project.")})
        hooks = getattr(settings, "PROVIDERKIT_API_HOOKS", {})
        if self.hook and self.hook not in hooks:
            raise ValidationError(
                {"hook": _("Choose a hook registered by this project.")}
            )
        if self.result not in RESULTS:
            raise ValidationError({"result": _("Unknown result.")})
        if self.url:
            _reject_credential_query(self.url)
        self._check_request()
        if self.url and self.source_id:
            home = urlsplit(self.source.url)
            target = urlsplit(self.url.replace("{", "").replace("}", ""))
            if (target.scheme, target.hostname, target.port) != (
                home.scheme,
                home.hostname,
                home.port,
            ):
                raise ValidationError({"url": _("Must stay on the site of the API.")})

    def _check_request(self):
        try:
            if self.format:
                Description.load(
                    {
                        "url": "https://example.org",
                        "format": self.format,
                        "delimiter": self.delimiter or ",",
                        "encoding": self.encoding or "utf-8-sig",
                    }
                )
            if self.pause is not None and (
                isinstance(self.pause, bool) or not 0 <= self.pause <= 60
            ):
                raise DescriptionError("pause", "must be from 0 to 60 seconds.")
            if self.pagination_kind:
                Pagination.load(
                    {
                        "kind": self.pagination_kind,
                        "param": self.pagination_param,
                        "start": self.pagination_start,
                        "size_param": self.pagination_size_param,
                        "size": self.pagination_size,
                        "path": self.pagination_path,
                        "total": self.pagination_total,
                    },
                    "pagination",
                )
            if self.url:
                found = _placeholders(self.url)
                _check_url(self.url, where="url", placeholders=found or None)
        except DescriptionError as error:
            field = error.where.replace(".", "_")
            known = {item.name for item in self._meta.fields}
            raise ValidationError(
                {field if field in known else "__all__": str(error)}
            ) from None

    def validate_description(self):
        try:
            Service.load(self.name, self.get_config())
            if self.source_id:
                config = self.source.get_config()
                services = dict(config.get("services") or {})
                services[self.name] = self.get_config()
                config["services"] = services
                Description.load(config)
        except DescriptionError as error:
            raise ValidationError(str(error)) from None

    def get_config(self):
        config = {
            "url": self.url,
            "records": self.records,
            "result": self.result,
            "value": self.value,
            "hook": self.hook,
            "fields": {item.name: item.get_config() for item in self.fields.all()}
            if self.pk
            else {},
            "rules": [item.get_config() for item in self.rules.all()]
            if self.pk
            else [],
            "arguments": [item.get_config() for item in self.arguments.all()]
            if self.pk
            else [],
        }
        if self.pk:
            given = list(self.parameters.all())
            config["params"] = {
                item.name: item.value for item in given if item.kind == "param"
            }
            config["headers"] = {
                item.name: item.value for item in given if item.kind == "header"
            }
        if self.format:
            config["format"] = self.format
        if self.delimiter:
            config["delimiter"] = self.delimiter
        if self.encoding:
            config["encoding"] = self.encoding
        if self.pause is not None:
            config["pause"] = self.pause
        if self.pagination_kind:
            config["pagination"] = {
                name: getattr(self, f"pagination_{name}")
                for name in (
                    "kind",
                    "param",
                    "start",
                    "size_param",
                    "size",
                    "path",
                    "total",
                )
            }
        return config

    @classmethod
    def store(cls, source, service):
        item = cls(
            source=source,
            name=service.name,
            url=service.url,
            format=service.format,
            delimiter=service.delimiter,
            encoding=service.encoding,
            records=service.records,
            pause=service.pause,
            result=service.result,
            value=service.value,
            hook=service.hook,
        )
        if service.pagination is not None:
            for name, value in vars(service.pagination).items():
                setattr(item, f"pagination_{name}", value)
        item.full_clean()
        item.save()
        for argument in service.arguments:
            argument_row = ApiServiceArgument(
                service=item,
                name=argument.name,
                place=argument.place,
                target=argument.target,
            )
            argument_row.full_clean()
            argument_row.save()
        for kind, values in (("param", service.params), ("header", service.headers)):
            for name, value in values.items():
                parameter = ApiServiceParameter(
                    service=item, kind=kind, name=name, value=value
                )
                parameter.full_clean()
                parameter.save()
        for name, field in service.fields.items():
            built = ApiServiceField.build(name, field)
            built.service = item
            built.save()
        for rule in service.rules:
            ApiServiceRule(service=item, **vars(rule)).save()
        item.validate_description()
        return item


class ApiServiceArgument(AuditedModel):
    class Place(models.TextChoices):
        PATH = "path", _("In the address")
        PARAM = "param", _("In a parameter")

    service: models.ForeignKey = models.ForeignKey(
        ApiService,
        verbose_name=_("service"),
        on_delete=models.CASCADE,
        related_name="arguments",
    )
    name: models.CharField = models.CharField(_("name"), max_length=80)
    place: models.CharField = models.CharField(
        _("place"), max_length=10, choices=Place, default=Place.PARAM
    )
    target: models.CharField = models.CharField(
        _("target"),
        max_length=80,
        blank=True,
        help_text=_("Parameter name. Empty uses the argument name."),
    )

    class Meta:
        verbose_name_plural = _("arguments")
        verbose_name = _("argument")
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["service", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        try:
            Argument.load(self.get_config(), "argument")
        except DescriptionError as error:
            field = "target" if error.where.endswith(".target") else "name"
            raise ValidationError({field: error.message}) from None

    def get_config(self):
        return {"name": self.name, "place": self.place, "target": self.target}


class ApiServiceParameter(AuditedModel):
    service: models.ForeignKey = models.ForeignKey(
        ApiService,
        verbose_name=_("service"),
        on_delete=models.CASCADE,
        related_name="parameters",
    )
    kind: models.CharField = models.CharField(
        _("kind"),
        max_length=10,
        choices=ApiParameter.Kind,
        default=ApiParameter.Kind.PARAM,
    )
    name: models.CharField = models.CharField(_("name"), max_length=100)
    value: models.CharField = models.CharField(_("value"), max_length=2000, blank=True)

    class Meta:
        verbose_name_plural = _("parameters")
        verbose_name = _("parameter")
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["service", "kind", "name"],
                name="%(app_label)s_%(class)s_unique",
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.name.lower() in _KEY_NAMES:
            raise ValidationError(
                {"name": _("This looks like a key. Type it in the section of the key, where it is "
                "encrypted.")}
            )  # fmt: skip
        if self.kind == ApiParameter.Kind.HEADER:
            try:
                Description.load(
                    {"url": "https://example.org", "headers": {self.name: self.value}}
                )
            except DescriptionError as error:
                raise ValidationError(error.message) from None


def _reject_credential_query(url):
    query = urlsplit(url.replace("{", "").replace("}", "")).query
    for name, _value in parse_qsl(query, keep_blank_values=True):
        if name.lower() in _KEY_NAMES:
            raise ValidationError(
                {
                    "url": _(
                        "This address holds a key. Type the key in the account, "
                        "where it is encrypted."
                    )
                }
            )


class ApiServiceField(AuditedModel):
    """One value to read from each record of a service."""

    service: models.ForeignKey = models.ForeignKey(
        ApiService,
        verbose_name=_("service"),
        on_delete=models.CASCADE,
        related_name="fields",
    )
    name: models.CharField = models.CharField(_("name"), max_length=100)
    path: models.CharField = models.CharField(_("path"), max_length=200, blank=True)
    constant: models.CharField = models.CharField(
        _("constant"), max_length=500, blank=True
    )
    type: models.CharField = models.CharField(
        _("type"), max_length=10, choices=ApiField.Type, default=ApiField.Type.TEXT
    )
    choices: models.TextField = models.TextField(_("choices"), blank=True)
    date_format: models.CharField = models.CharField(
        _("date format"), max_length=40, blank=True
    )
    decimal_mark: models.CharField = models.CharField(
        _("decimal mark"),
        max_length=1,
        choices=ApiField.DecimalMark,
        default=ApiField.DecimalMark.POINT,
    )
    multiplier: models.CharField = models.CharField(
        _("multiplier"), max_length=20, default="1"
    )
    decimals: models.PositiveSmallIntegerField = models.PositiveSmallIntegerField(
        _("decimals"), null=True, blank=True
    )
    required: models.BooleanField = models.BooleanField(_("required"), default=True)

    class Meta:
        verbose_name_plural = _("fields")
        verbose_name = _("field")
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["service", "name"], name="%(app_label)s_%(class)s_unique"
            )
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        _parse_choices(self.choices)
        try:
            Field.load(self.get_config(), self.name or "field")
        except DescriptionError as error:
            raise ValidationError(str(error)) from None

    def get_config(self):
        names = (
            "path",
            "constant",
            "type",
            "date_format",
            "decimal_mark",
            "multiplier",
            "decimals",
        )
        return {name: getattr(self, name) for name in names} | {
            "choices": _parse_choices(self.choices),
            "required": self.required,
        }

    @classmethod
    def build(cls, name, field):
        values = dict(vars(field))
        values["choices"] = "\n".join(f"{k} = {v}" for k, v in field.choices.items())
        return cls(name=name, **values)


class ApiServiceRule(AuditedModel):
    service: models.ForeignKey = models.ForeignKey(
        ApiService,
        verbose_name=_("service"),
        on_delete=models.CASCADE,
        related_name="rules",
    )
    path: models.CharField = models.CharField(_("path"), max_length=200)
    test: models.CharField = models.CharField(
        _("test"), max_length=10, choices=ApiRule.Test, default=ApiRule.Test.FILLED
    )
    value: models.CharField = models.CharField(_("value"), max_length=1000, blank=True)
    otherwise: models.CharField = models.CharField(
        _("otherwise"),
        max_length=10,
        choices=ApiRule.Otherwise,
        default=ApiRule.Otherwise.SKIP,
    )

    class Meta:
        verbose_name_plural = _("rules")
        verbose_name = _("rule")
        ordering = ["id"]

    def __str__(self):
        return f"{self.path} {self.get_test_display()} {self.value}".strip()

    def get_config(self):
        return {
            name: getattr(self, name) for name in ("path", "test", "value", "otherwise")
        }
