# mypy: ignore-errors
# ruff: noqa
import pytest

from crowdraise.deals import agent, review, tasks
from crowdraise.platform import rt


@pytest.fixture(autouse=True)
def published(monkeypatch):
    """Every `rt.publish` is recorded as (channel, type, data); Celery tasks run inline."""
    sent: list[tuple[str, str, dict]] = []
    monkeypatch.setattr(rt, "publish", lambda ch, typ, data, *a, **k: sent.append((ch, typ, data)))
    monkeypatch.setattr(tasks.run_agent, "delay", lambda rid: agent.execute(rid))
    monkeypatch.setattr(tasks.review_llm, "apply_async", lambda args, **k: review.run_llm(args[0]))
    return sent
