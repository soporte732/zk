import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    APP_NAME: str = os.getenv("APP_NAME", "ZKPanel Admin — inBio460")
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))

    # Panel ZKTeco inBio460
    PANEL_IP: str = os.getenv("PANEL_IP", "192.168.0.201")
    PANEL_PORT: int = int(os.getenv("PANEL_PORT", "4370"))
    PANEL_PASSWORD: str = os.getenv("PANEL_PASSWORD", "")
    PANEL_TIMEOUT: float = float(os.getenv("PANEL_TIMEOUT", "5.0"))
    RTLOG_POLL_INTERVAL: float = float(os.getenv("RTLOG_POLL_INTERVAL", "1.5"))

    # SQLite
    DATA_DIR: Path = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    DB_PATH: Path = Path(os.getenv("DB_PATH", str(DATA_DIR / "zkpanel.db")))

    # Auth
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "admin123")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "change-me-in-production-zkpanel-secret-key")
    TOKEN_EXPIRE_HOURS: int = int(os.getenv("TOKEN_EXPIRE_HOURS", "24"))


settings = Settings()
settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
