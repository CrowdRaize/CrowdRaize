from crowdraise.platform import seed
from crowdraise.startups.models import Startup


def seed_startups(ctx: seed.SeedContext) -> None:
    owner = ctx.ref("platform.users.founder1")
    startup, created = Startup.objects.get_or_create(
        slug="handyloop",
        defaults={
            "owner": owner,
            "name": "HandyLoop",
            "tagline": "Marketplace for home repair pros",
            "industry": "ecommerce",
            "stage": "mvp",
        },
    )
    ctx.counted(created)
    ctx.set_ref("startups.handyloop", startup)


seed.register("startups", seed_startups, depends=["platform.users"], profiles={"demo"})
