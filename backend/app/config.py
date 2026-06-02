from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "Competitive Radar"
    debug: bool = True

    openai_api_key: str = ""
    google_api_key: str = ""

    postgres_dsn: str = (
        "postgresql://radar:radar@localhost:5432/radar"
    )
    redis_dsn: str = "redis://localhost:6379/0"

    primary_provider: str = "openai"
    openai_model: str = "gpt-4o"
    google_model: str = "gemini-2.5-flash"

    vector_dimension: int = 1536
    max_react_steps: int = 15

    class Config:
        env_file = ".env"
        env_prefix = "RADAR_"


settings = Settings()
