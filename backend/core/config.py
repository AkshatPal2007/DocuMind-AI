import os

from dotenv import load_dotenv

load_dotenv()

EMBEDDING_DIMENSIONS = 768
EMBEDDING_BATCH_SIZE = 25


class Settings:
    SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
    SUPABASE_PUBLISHABLE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
    SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
    if EMBEDDING_MODEL not in {"gemini-embedding-001", "gemini-embedding-2"}:
        raise ValueError("EMBEDDING_MODEL must be gemini-embedding-001 or gemini-embedding-2.")
    NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "")
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
    DEFAULT_MODEL_ID = os.getenv("DEFAULT_MODEL_ID", "")

    CORS_ORIGINS = [
        origin.strip().rstrip("/")
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost:3000,http://localhost:5173"
        ).split(",")
        if origin.strip()
    ]

    QUERIES_PER_USER = int(os.getenv("QUERIES_PER_USER", "30"))
    QUERIES_GLOBAL = int(os.getenv("QUERIES_GLOBAL", "150"))
    UPLOADS_PER_USER = int(os.getenv("UPLOADS_PER_USER", "5"))
    UPLOADS_GLOBAL = int(os.getenv("UPLOADS_GLOBAL", "20"))
    # Integer microdollars. Zero disables paid requests even with keys configured.
    SPEND_USER_MICRO_USD = int(os.getenv("SPEND_USER_MICRO_USD", "0"))
    SPEND_GLOBAL_MICRO_USD = int(os.getenv("SPEND_GLOBAL_MICRO_USD", "0"))
    # Operator-provided upper-bound rates across enabled models, USD per million tokens.
    MAX_INPUT_USD_PER_MTOK = int(os.getenv("MAX_INPUT_USD_PER_MTOK", "0"))
    MAX_OUTPUT_USD_PER_MTOK = int(os.getenv("MAX_OUTPUT_USD_PER_MTOK", "0"))


settings = Settings()
