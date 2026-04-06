from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0

    # Rate limiting
    default_rate_limit: int = 100
    default_window_seconds: int = 60
    burst_multiplier: int = 2

    # App
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    class Config:
        env_file = ".env"

# Single shared instance — imported everywhere else
settings = Settings()
