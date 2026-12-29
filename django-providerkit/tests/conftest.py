import pytest
from django.db import connection


def _ensure_service_tables():
    from django_providerkit.sources import (
        ApiService,
        ApiServiceArgument,
        ApiServiceField,
        ApiServiceParameter,
        ApiServiceRule,
        ApiSource,
    )

    existing = set(connection.introspection.table_names())
    missing = [
        model
        for model in (
            ApiService,
            ApiServiceArgument,
            ApiServiceParameter,
            ApiServiceField,
            ApiServiceRule,
        )
        if model._meta.db_table not in existing
    ]
    table = ApiSource._meta.db_table
    needs_base = False
    if table in connection.introspection.table_names():
        with connection.cursor() as cursor:
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    cursor, table
                )
            }
        needs_base = "base" not in columns
    if not missing and not needs_base:
        return
    with connection.schema_editor() as editor:
        for model in missing:
            editor.create_model(model)
        if needs_base:
            editor.add_field(ApiSource, ApiSource._meta.get_field("base"))


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock():
        _ensure_service_tables()
