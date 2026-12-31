"""Fixed texts and limits of the legal module."""

LEGAL_DISCLAIMER = (
    "This is an AI-generated informational draft, not legal advice. Consult a qualified lawyer before signing."
)
DEFAULT_JURISDICTION = "US-DE"
JURISDICTION_LABELS = {"US-DE": "US federal + Delaware"}
QUESTIONS_PER_DAY = 20
QUESTION_MAX_CHARS = 1000
DRAFTS_PER_DAY = 5  # generated drafts for one contract in a UTC day; edits by the parties do not count
ANSWER_MAX_CHARS = 2000
QA_SHOWN = 50
QA_IN_PROMPT = 5
# Must never appear in text the legal AI tasks return (LI-11: information only). Compared in lower case.
LEGAL_FORBIDDEN_WORDING = (
    "you should invest",
    "do not invest",
    "don't invest",
    "i recommend signing",
    "you should sign",
    "do not sign",
    "guaranteed return",
)
# The labels every response with legal AI output carries (LI-1, LI-11).
LABELS = {
    "ai_generated": True,
    "advisory_scope": "information_only",
    "legal_disclaimer": True,
    "disclaimer": LEGAL_DISCLAIMER,
}
