import os

from pathlib import Path
from datetime import timedelta
from dotenv import load_dotenv


class Config:

    BASE_DIR = Path(__file__).resolve().parent

    PROJECT_ROOT = BASE_DIR.parent

    load_dotenv(PROJECT_ROOT / ".env")

    APP_ENV = os.getenv("APP_ENV", "production")

    APP_ORIGIN = os.getenv(
        "APP_ORIGIN",
        "http://127.0.0.1:5000"
    ).rstrip("/")

    SECRET_KEY = os.getenv("SECRET_KEY")

    DATABASE_PATH = os.getenv(
        "DATABASE_PATH",
        str(BASE_DIR / "data_link.db")
    )

    FRONTEND_FOLDER = str(
        PROJECT_ROOT / "frontend"
    )

    UPLOAD_FOLDER = str(
        PROJECT_ROOT / "uploads"
    )

    CLEANED_FOLDER = str(
        PROJECT_ROOT / "cleaned"
    )

    MODEL_FOLDER = os.getenv("MODEL_FOLDER", str(PROJECT_ROOT / "models" / "trained"))

    MAX_FILE_SIZE = 50 * 1024 * 1024

    # Allow extra space for multipart upload metadata.
    MAX_CONTENT_LENGTH = 52 * 1024 * 1024

    SESSION_COOKIE_NAME = "datalink_session"

    SESSION_COOKIE_HTTPONLY = True

    SESSION_COOKIE_SECURE = (
        APP_ENV != "development"
    )

    SESSION_COOKIE_SAMESITE = "Strict"

    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

    PORT = int(os.getenv("PORT", "5000"))

    DEBUG = False
