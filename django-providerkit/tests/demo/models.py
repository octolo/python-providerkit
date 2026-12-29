from django.db import models
from django_providerkit import ProviderField


class Country(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=8, unique=True)
    provider = ProviderField(package_name="providerkit")

    class Meta:
        ordering = ["name"]
        verbose_name = "country"
        verbose_name_plural = "countries"

    def __str__(self):
        return self.name

    def records(self):
        """Country records from the selected local provider or configured API."""
        from .records import country_records

        provider = self.provider.get_provider() if self.provider else None
        return country_records(provider)


class Language(models.Model):
    name = models.CharField(max_length=100)
    country = models.ForeignKey(
        Country, on_delete=models.CASCADE, related_name="languages"
    )
    provider = ProviderField(package_name="providerkit")

    class Meta:
        ordering = ["name"]
        verbose_name = "language"
        verbose_name_plural = "languages"

    def __str__(self):
        return self.name

    def letters(self):
        """Letters from the selected local provider or configured API."""
        from .records import alphabet_letters

        provider = self.provider.get_provider() if self.provider else None
        return alphabet_letters(provider)
