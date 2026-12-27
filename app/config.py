"""Settings read from environment variables (and a local .env file in development)."""
import os

from dotenv import load_dotenv

load_dotenv()


class Settings:
    tms_base_url: str = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
    tms_api_key: str = os.getenv("TMS_API_KEY", "")
    # The TMS allows 30 requests per minute per key.
    tms_rate_limit_per_minute: int = int(os.getenv("TMS_RATE_LIMIT_PER_MINUTE", "30"))
    tms_max_attempts: int = int(os.getenv("TMS_MAX_ATTEMPTS", "6"))
    tms_timeout_seconds: float = float(os.getenv("TMS_TIMEOUT_SECONDS", "15"))
    # One call (all retries together) gives up after this long; a lost write is then checked by reading the shipment.
    tms_call_budget_seconds: float = float(os.getenv("TMS_CALL_BUDGET_SECONDS", "30"))

    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")

    # The graders' test hooks (/api/eval/...) are only mounted when this is "1".
    enable_eval_hooks: bool = os.getenv("ENABLE_EVAL_HOOKS", "0") == "1"

    db_path: str = os.getenv("DB_PATH", "data/app.db")
    # Optional Postgres (Supabase "Session pooler" string). Empty, or unreachable at startup: SQLite.
    database_url: str = os.getenv("DATABASE_URL", "")

    # Poller: reads new NDRs from the TMS feed (the webhook drops events, so we always poll).
    # Off by default so a dev run never starts messaging the 2,000 seed customers.
    poller_enabled: bool = os.getenv("POLLER_ENABLED", "0") == "1"
    poll_interval_seconds: int = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))
    poll_max_new_per_cycle: int = int(os.getenv("POLL_MAX_NEW_PER_CYCLE", "10"))
    # Only failures this recent get a chat (brief: reach the customer within 30 minutes).
    poll_max_age_minutes: int = int(os.getenv("POLL_MAX_AGE_MINUTES", "120"))
    poll_full_rescan_seconds: int = int(os.getenv("POLL_FULL_RESCAN_SECONDS", "3600"))

    # No reply: one reminder after this long, then hand to the desk after this long again.
    silence_check_enabled: bool = os.getenv("SILENCE_CHECK_ENABLED", "1") == "1"
    reminder_after_minutes: float = float(os.getenv("REMINDER_AFTER_MINUTES", "30"))
    handoff_after_minutes: float = float(os.getenv("HANDOFF_AFTER_MINUTES", "60"))


settings = Settings()
