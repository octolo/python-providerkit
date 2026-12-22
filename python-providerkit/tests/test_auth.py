from providerkit.kit.auth import clear_auth_cache, drop_auth, remember_auth, store_auth


def setup_function() -> None:
    clear_auth_cache()


def teardown_function() -> None:
    clear_auth_cache()


def test_remember_auth_loads_once_and_keeps_any_payload() -> None:
    calls = {"count": 0}

    def load() -> tuple[dict[str, str], float]:
        calls["count"] += 1
        return {"token": "abc", "cookie": "session"}, 60

    assert remember_auth("inpi|user", load) == {"token": "abc", "cookie": "session"}
    assert remember_auth("inpi|user", load) == {"token": "abc", "cookie": "session"}
    assert calls["count"] == 1


def test_expired_auth_is_loaded_again() -> None:
    store_auth("maileva|user", "old", -1)
    calls = {"count": 0}

    def load() -> tuple[str, float]:
        calls["count"] += 1
        return "new", 60

    assert remember_auth("maileva|user", load) == "new"
    assert calls["count"] == 1


def test_drop_auth_keeps_a_newer_value() -> None:
    store_auth("inpi|user", "fresh", 60)
    drop_auth("inpi|user", "stale")

    assert remember_auth("inpi|user", lambda: ("other", 60)) == "fresh"
