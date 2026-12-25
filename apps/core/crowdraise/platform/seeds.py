"""Built-in seeders (PLAT-F19)."""

from crowdraise.platform import seed

seed.register("platform.users", seed.seed_platform_users)
