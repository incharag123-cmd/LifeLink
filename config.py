import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Application configuration loaded from environment variables."""

    BASE_DIR = os.path.abspath(os.path.dirname(__file__))
    SECRET_KEY = os.environ.get("SECRET_KEY", "lifelink-dev-secret-key-change-in-prod")
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH", os.path.join(BASE_DIR, "lifelink.db")
    )
    PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://127.0.0.1:5000").rstrip("/")

    # Admin defaults (seeded once into admins table)
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "LifeLink@Admin2026")

    # Telephony (Exotel / Twilio / Sandbox)
    TELEPHONY_PROVIDER = os.environ.get("TELEPHONY_PROVIDER", "auto").strip().lower()
    TELEPHONY_WEBHOOK_SECRET = os.environ.get("TELEPHONY_WEBHOOK_SECRET", "").strip()
    ALERT_COOLDOWN_MINUTES = int(os.environ.get("ALERT_COOLDOWN_MINUTES", "30") or 30)

    # Exotel (India)
    EXOTEL_API_KEY = os.environ.get("EXOTEL_API_KEY", "").strip()
    EXOTEL_API_TOKEN = os.environ.get("EXOTEL_API_TOKEN", "").strip()
    EXOTEL_ACCOUNT_SID = os.environ.get("EXOTEL_ACCOUNT_SID", "").strip()
    EXOTEL_SUBDOMAIN = os.environ.get("EXOTEL_SUBDOMAIN", "api.exotel.com").strip()
    EXOTEL_CALLER_ID = os.environ.get("EXOTEL_CALLER_ID", "").strip()
    # AppBazaar flow ID used for outbound donor calls (Greeting -> Hangup flow).
    EXOTEL_APP_ID = os.environ.get("EXOTEL_APP_ID", "").strip()
    EXOTEL_SENDER_ID = os.environ.get("EXOTEL_SENDER_ID", "LIFELK").strip()
    EXOTEL_DLT_ENTITY_ID = os.environ.get("EXOTEL_DLT_ENTITY_ID", "").strip()
    EXOTEL_DLT_TEMPLATE_ID = os.environ.get("EXOTEL_DLT_TEMPLATE_ID", "").strip()
    EXOTEL_SMS_TYPE = os.environ.get("EXOTEL_SMS_TYPE", "transactional_opt_in").strip()

    # Twilio
    TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "").strip()

    # Optional Internet notification settings (SMTP & Webhook)
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASS = os.environ.get("SMTP_PASS", "").strip()
    SMTP_FROM = os.environ.get("SMTP_FROM", "alerts@lifelink.local").strip()
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"

    INTERNET_WEBHOOK_URL = os.environ.get("INTERNET_WEBHOOK_URL", "").strip()
    INTERNET_TIMEOUT_SECONDS = float(
        os.environ.get("INTERNET_TIMEOUT_SECONDS", "5") or 5
    )

    # Legacy compatibility aliases
    SMS_MODE = TELEPHONY_PROVIDER
    SMS_GATEWAY_URL = os.environ.get("SMS_GATEWAY_URL", "").strip()
    SMS_GATEWAY_TOKEN = os.environ.get("SMS_GATEWAY_TOKEN", "").strip()
