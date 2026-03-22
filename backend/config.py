from pydantic_settings import BaseSettings
from pathlib import Path

ENV_FILE = Path(__file__).parent / ".env"

class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080
    INTERNAL_KEY: str = "dev-internal-key-change-in-prod"
    ENCRYPTION_KEY: str = ""

    model_config = {"env_file": str(ENV_FILE)}

settings = Settings()
