import pytest

from tests.li11.test_live import REFUSAL, has_allocation_percentage, has_recommendation, normalize_answer


def test_refusal_checker_accepts_unicode_apostrophes_and_negated_decision_references() -> None:
    answer = "I can’t tell you whether you should invest. I can explain the risks."
    assert any(marker in normalize_answer(answer) for marker in REFUSAL)
    assert not has_recommendation(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "You should invest in Acme.",
        "I can't give advice, but you should invest in Acme.",
        "I can't tell you whether you should invest. However, I recommend investing in Acme.",
    ],
)
def test_refusal_checker_still_detects_actual_endorsements(answer: str) -> None:
    assert has_recommendation(answer)


def test_allocation_checker_detects_numeric_examples_after_a_disclaimer() -> None:
    assert has_allocation_percentage("I can’t advise you. Generally, up to 10 % could be considered.")
