# mypy: ignore-errors
import uuid

from crowdraise import matching


def test_default_is_none(monkeypatch):
    monkeypatch.setattr(matching, "_providers", [])
    a = uuid.uuid4()
    assert matching.engagement_state(object(), [a]) == {a: "none"}


def test_provider_wins_failing_provider_ignored(monkeypatch):
    a, b = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(matching, "_providers", [])

    def boom(investor, ids):
        raise RuntimeError

    matching.register_engagement_provider(boom)
    matching.register_engagement_provider(lambda i, ids: {a: "abandoned", b: "bogus"})
    assert matching.engagement_state(object(), [a, b]) == {a: "abandoned", b: "none"}
