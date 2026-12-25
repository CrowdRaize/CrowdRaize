"""MATCH-F02 seeder: populates MatchScore rows for demo and test profiles."""

from crowdraise.platform import seed

from . import search_docs, services


def seed_scores(ctx: seed.SeedContext) -> None:
    scored, _, _ = services.rebuild_all()
    synced, _ = search_docs.rebuild_all()
    ctx.counted(scored > 0 or synced > 0)


seed.register("matching.scores", seed_scores, depends=["onboarding.profiles", "startups"], profiles={"demo", "test"})
