# mypy: ignore-errors
from crowdraise import advisory


def test_no_rules_denies(monkeypatch):
    monkeypatch.setattr(advisory, "_rules", [])
    assert advisory.has_access(object(), object()) is False


def test_any_rule_grants_and_failures_are_ignored(monkeypatch):
    monkeypatch.setattr(advisory, "_rules", [])

    def boom(u, s):
        raise RuntimeError

    advisory.register_access_rule(boom)
    advisory.register_access_rule(lambda u, s: False)
    assert advisory.has_access(object(), object()) is False
    advisory.register_access_rule(lambda u, s: True)
    assert advisory.has_access(object(), object()) is True
