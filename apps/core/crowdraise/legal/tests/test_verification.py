# mypy: ignore-errors
# ruff: noqa: S101
"""The number and text checks (LEGAL-T44 to T49). Pure functions."""

import pytest

from crowdraise.legal.verification import diff_text, verify_numbers

TERMS = {
    "investment_amount": 25_000_000,
    "equity_pct": "12.50",
    "fees": {"investor_pct": "1.00", "founder_pct": "2.00"},
    "funding_phases": [{"seq": 1, "amount": 25_000_000, "due_date": "2027-03-01"}],
}
TEXT = "The investor pays USD 250,000.00 on 2027-03-01 for 12.5% of the shares. Fees: 1.00% and 2%."


def failed(terms, text=TEXT):
    return {(row["term_key"], row["reason"]) for row in verify_numbers(terms, text, [])["mismatches"]}


def test_legal_t44_correct() -> None:
    result = verify_numbers(TERMS, TEXT, [])
    assert result["passed"] and result["checked_count"] == 6 and result["mismatches"] == []


@pytest.mark.parametrize(
    ("change", "key"),
    [
        ({"investment_amount": 25_000_001}, "investment_amount"),
        ({"equity_pct": "12.05"}, "equity_pct"),
        ({"discount_pct": "20.00"}, "discount_pct"),
        ({"valuation_cap": 100}, "valuation_cap"),
        ({"fees": {"investor_pct": "3.00"}}, "platform_fee_investor_pct"),
    ],
)
def test_legal_t45_t48_wrong_or_absent_number(change, key) -> None:
    assert (key, "not_in_text") in failed({**TERMS, **change})


def test_legal_t46_t47_rows_and_strict_types() -> None:
    late = [{"seq": 1, "amount": 25_000_000, "due_date": "2027-04-01"}]
    assert failed({**TERMS, "funding_phases": late}) == {("funding_phases[1].due_date", "not_in_text")}
    assert ("funding_phases.sum", "value") in failed({**TERMS, "funding_phases": [{"seq": 1, "amount": 100}]})
    assert failed({**TERMS, "investment_amount": 25_000_000.0}) == {("investment_amount", "value")}
    assert ("investment_amount", "value") in failed({**TERMS, "investment_amount": True})
    odd = [{"seq": 1, "amount": 25_000_000, "due_date": "2027-3-1"}]
    assert failed({**TERMS, "funding_phases": odd}) == {("funding_phases[1].due_date", "value")}


def test_partial_numbers_do_not_count() -> None:
    assert failed({"investment_amount": 5_000_000}, "USD 250,000.00") == {("investment_amount", "not_in_text")}
    assert failed({"equity_pct": "2.50"}, "12.50%") == {("equity_pct", "not_in_text")}


def test_unmatched_figures_are_listed_but_do_not_fail() -> None:
    clauses = [
        {"id": "a", "category": "equity", "body": "Pay USD 9.99 and 44%."},
        {"id": "b", "category": "negotiated", "body": "Founder: what about 45%?"},
    ]
    result = verify_numbers(TERMS, TEXT, clauses)
    assert result["passed"] and [row["clause_id"] for row in result["unmatched"]] == ["a", "a"]


def test_legal_t49_text_difference() -> None:
    assert diff_text("same", "same") == {"passed": True, "differences": []}
    (difference,) = diff_text("The SECRET text", "The other text")["differences"]
    assert difference["first_difference_offset"] == 4 and "SECRET" not in str(difference)
    assert diff_text("abc", "ab")["differences"][0]["first_difference_offset"] == 2
