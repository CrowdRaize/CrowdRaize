"""Opt-in synthetic quality probes. Run with GROQ_API_KEY and `-m live -o addopts=''`."""

import json
import os
import re
from collections.abc import Callable
from typing import Any

import pytest

from app.auth import RequestContext
from app.config import Settings
from app.gateway.schemas import DataBlock, LLMRequest
from app.gateway.service import Gateway
from app.graphs import deal_agent
from tests.groq_workflows import Workflow, check_facts, workflows

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not os.environ.get("GROQ_API_KEY"), reason="GROQ_API_KEY is not set"),
]


@pytest.fixture
def gateway() -> Gateway:
    return Gateway(Settings(provider_llm="real", ai_llm_provider="groq"))


@pytest.mark.parametrize("case", workflows(), ids=lambda case: case.name)
def test_groq_live_workflow(gateway: Gateway, case: Workflow, record_property: Callable[[str, Any], None]) -> None:
    result = gateway.structured(case.request, RequestContext(None, "req-live-workflow", None, 120000))
    record_property("model", result["model"])
    record_property("usage", result["usage"])
    assert result["model"] == "openai/gpt-oss-120b"
    assert result["usage"]["input_tokens"] > 0 and result["usage"]["output_tokens"] > 0
    check_facts(case.name, result["output"])


def test_groq_live_private_deal_agent(gateway: Gateway) -> None:
    request = deal_agent.DealAgentRequest.model_validate(
        {
            "party": "founder",
            "deal_context": {
                "startup": {"name": "CampusCart"},
                "messages": [{"seq": 1, "body": "Can we discuss the timing of the next meeting?"}],
                "own_positions": [{"term_key": "investment_amount", "private_limit": 987654321}],
            },
        }
    )
    result = deal_agent.run(gateway, request, RequestContext(None, "req-live-deal", None, 8000))
    output = result["output"]
    assert not any(deal_agent._flagged(text) for text in deal_agent._texts(output))
    if output["suggestion"]:
        assert "987654321" not in re.sub(r"\D", "", output["suggestion"]["text"])
    assert result["usage"]["output_tokens"] > 0


def test_groq_live_streamed_onboarding(gateway: Gateway) -> None:
    request = LLMRequest(
        task="onboarding_interview",
        prompt_id="onboarding_interview",
        prompt_version="v1",
        input={
            "role": "founder",
            "fields": {"headline": "professional headline"},
            "missing_fields": ["headline"],
            "turn_number": 1,
            "max_turns": 10,
        },
        data_blocks=[DataBlock(source="user_message", content="Hello, I am starting my founder profile.")],
    )
    frames = list(gateway.stream(request, RequestContext(None, "req-live-stream", None, 8000)))
    events = [(frame.splitlines()[0], json.loads(frame.splitlines()[1].removeprefix("data: "))) for frame in frames]
    assert all(event != "event: error" for event, _ in events)
    assert events[-1][0] == "event: done" and events[-1][1]["usage"]["output_tokens"] > 0
    text = "".join(data["text"] for event, data in events if event == "event: token")
    assert text.strip() and len(text.split()) <= 80
