from providerkit.kit import memory


def setup_function() -> None:
    memory.clear()


def teardown_function() -> None:
    memory.clear()


def test_remember_reuses_a_value_until_it_expires() -> None:
    calls = {"count": 0}

    def load() -> tuple[dict[str, str], float]:
        calls["count"] += 1
        return {"siren": "917432254"}, 60

    assert memory.remember("company|917432254", load) == {"siren": "917432254"}
    assert memory.remember("company|917432254", load) == {"siren": "917432254"}
    assert calls["count"] == 1


def test_expired_value_is_loaded_again() -> None:
    memory.store("company|917432254", {"siren": "old"}, -1)
    calls = {"count": 0}

    def load() -> tuple[dict[str, str], float]:
        calls["count"] += 1
        return {"siren": "917432254"}, 60

    assert memory.get("company|917432254") is None
    assert memory.remember("company|917432254", load) == {"siren": "917432254"}
    assert calls["count"] == 1


def test_consume_returns_the_value_once() -> None:
    memory.store("ticket", "once", 60)

    assert memory.consume("ticket") == "once"
    assert memory.consume("ticket") is None
    assert memory.get("ticket") is None


def test_purge_removes_expired_values_and_keeps_the_others() -> None:
    memory.store("fresh", "kept", 60)
    memory.store("expired", "old", -1)

    assert memory.purge() == 1
    assert memory.get("expired") is None
    assert memory.get("fresh") == "kept"


def test_clear_prefix_leaves_other_values() -> None:
    memory.store("auth:inpi", "token", 60)
    memory.store("company|917432254", {"siren": "917432254"}, 60)

    memory.clear_prefix("auth:")

    assert memory.get("auth:inpi") is None
    assert memory.get("company|917432254") == {"siren": "917432254"}
