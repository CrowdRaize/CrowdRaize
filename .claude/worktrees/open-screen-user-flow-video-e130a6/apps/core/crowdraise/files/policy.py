"""Per-kind upload policy: maximum size and the MIME types libmagic may report for the content."""

from dataclasses import dataclass

MB = 1_048_576

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV = "text/csv"
MARKDOWN = "text/markdown"
PLAIN = "text/plain"
ZIP = "application/zip"
JSON = "application/json"


@dataclass(frozen=True)
class KindPolicy:
    max_bytes: int
    mimes: tuple[str, ...]


POLICIES: dict[str, KindPolicy] = {
    "cv": KindPolicy(10 * MB, (PDF, DOCX)),
    "id_front": KindPolicy(8 * MB, (JPEG, PNG)),
    "id_back": KindPolicy(8 * MB, (JPEG, PNG)),
    "selfie": KindPolicy(8 * MB, (JPEG, PNG)),
    "pnl_attachment": KindPolicy(10 * MB, (PDF, PNG, JPEG, XLSX, CSV)),
    "milestone_evidence": KindPolicy(10 * MB, (PDF, PNG, JPEG, XLSX, CSV)),
    "kb_source": KindPolicy(20 * MB, (PDF, MARKDOWN, PLAIN, DOCX)),
    "agent_package": KindPolicy(50 * MB, (ZIP, JSON)),
    "pitch_artifact": KindPolicy(25 * MB, (PDF, PPTX)),
    "template_approval": KindPolicy(10 * MB, (PDF, PNG, JPEG)),
    "contract_pdf": KindPolicy(25 * MB, (PDF,)),
    "signed_contract": KindPolicy(25 * MB, (PDF,)),
    "other": KindPolicy(10 * MB, (PDF, PNG, JPEG)),
}
