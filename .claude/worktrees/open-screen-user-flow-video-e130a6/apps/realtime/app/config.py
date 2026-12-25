from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Real-time gateway settings, read from the environment."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    core_internal_url: str = "http://localhost:8000"
    rt_allowed_origins: str = ""  # comma list, exact match
    rt_max_connections_per_user: int = Field(default=20, gt=0)
    jwt_signing_key: str = Field(default="", repr=False)  # user access tokens until AUTH-F08 replaces the verifier
    service_jwt_keys: str = Field(default="", repr=False)
    service_jwt_active_kid: str = ""
    log_level: str = "INFO"

    # Protocol timings (seconds). Tests shorten them; production uses the spec values.
    heartbeat_interval_s: float = 25.0
    pong_timeout_s: float = 60.0
    core_timeout_s: float = 3.0
    send_queue_size: int = 100

    @property
    def allowed_origins(self) -> set[str]:
        return {origin.strip() for origin in self.rt_allowed_origins.split(",") if origin.strip()}
