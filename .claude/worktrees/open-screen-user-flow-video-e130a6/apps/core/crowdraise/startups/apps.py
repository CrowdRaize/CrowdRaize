import copy
from collections.abc import Callable

from django.apps import AppConfig


class StartupsConfig(AppConfig):
    name = "crowdraise.startups"
    label = "startups"
    verbose_name = "Startups and pitches"

    def ready(self) -> None:
        from django.conf import settings

        from crowdraise.platform.ai_client import FAKE_STRUCTURED_DEFAULTS
        from crowdraise.startups import pitch_steps

        def demo_turn(request: dict[str, object]) -> dict[str, object] | None:
            if not settings.PITCH_DEMO_FAKE_COMPLETE:
                return None
            key = str(request.get("input", {}).get("step_key", ""))  # type: ignore[attr-defined]
            if key not in pitch_steps.BY_KEY:
                return None
            return {
                "reply": "Thanks, that is everything I need for this step.",
                "sufficient": True,
                "structured_answer": pitch_steps.example(key),
                "draft_answer": {},
                "missing": [],
            }

        FAKE_STRUCTURED_DEFAULTS["pitch_turn"] = demo_turn

        from crowdraise.accounts.models import User
        from crowdraise.files import services as files
        from crowdraise.files.models import Document
        from crowdraise.startups import services as startups
        from crowdraise.startups.artifacts import templates
        from crowdraise.startups.models import Artifact

        templates.validate_all()

        from crowdraise.startups import artifacts as art
        from crowdraise.startups.artifacts import feasibility

        art.register(
            "feasibility",
            content_fn=feasibility.feasibility_content,
            render_fn=feasibility.render_feasibility_pdf,
            format="pdf",
            task="artifact_feasibility",
            prompt_id="artifact_feasibility",
            prompt_version="v1",
            schema_id="artifact/feasibility.v1",
        )

        from crowdraise.startups.artifacts import deck

        art.register(
            "deck",
            content_fn=deck.deck_content,
            render_fn=deck.render_deck_pptx,
            format="pptx",
            task="artifact_deck",
            prompt_id="artifact_deck",
            prompt_version="v1",
            schema_id="artifact/deck.v1",
        )

        from crowdraise.startups.artifacts import proposal, summary

        for kind, content_fn, render_fn, task in (
            ("proposal", proposal.proposal_content, proposal.render_proposal_pdf, "artifact_proposal"),
            ("summary", summary.summary_content, summary.render_summary_pdf, "artifact_summary"),
        ):
            art.register(
                kind,
                content_fn=content_fn,
                render_fn=render_fn,
                format="pdf",
                task=task,
                prompt_id=task,
                prompt_version="v1",
                schema_id=f"artifact/{kind}.v1",
            )

        def example_of(kind: str) -> Callable[[dict[str, object]], dict[str, object] | None]:
            def fn(_request: dict[str, object]) -> dict[str, object] | None:
                schema = templates.output_schema(kind)
                return copy.deepcopy(schema["examples"][0]) if schema else None

            return fn

        def quality_default(_request: dict[str, object]) -> dict[str, object] | None:
            dims = ("grounding", "specificity", "consistency", "completeness", "investor_usefulness", "clarity")
            return {"scores": dict.fromkeys(dims, 4), "weak_sections": [], "notes": ""}

        from crowdraise.startups.qa import documents as qa_documents

        qa_documents.register()

        FAKE_STRUCTURED_DEFAULTS["artifact_quality_check"] = quality_default
        FAKE_STRUCTURED_DEFAULTS["artifact_feasibility"] = example_of("feasibility")
        FAKE_STRUCTURED_DEFAULTS["artifact_deck"] = example_of("deck")
        FAKE_STRUCTURED_DEFAULTS["artifact_proposal"] = example_of("proposal")
        FAKE_STRUCTURED_DEFAULTS["artifact_summary"] = example_of("summary")

        def can_read(user: User, document: Document) -> bool:
            artifact = Artifact.objects.filter(file=document, status="ready").select_related("startup").first()
            return artifact is not None and startups.visible_to(user).filter(pk=artifact.startup_id).exists()

        files.register_access_rule("pitch_artifact", can_read)
