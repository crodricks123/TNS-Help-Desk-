"""Runtime settings, read from environment variables once at import time."""
import os
from pathlib import Path


def _load_local_mail_settings() -> None:
    """Read only mail-related values from a local .env without another dependency."""
    allowed = {"SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_SENDER", "APP_URL"}
    env_file = Path(__file__).resolve().parent.parent / ".env"
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith("#") or "=" not in entry:
            continue
        name, value = entry.split("=", 1)
        name, value = name.strip(), value.strip()
        if name not in allowed:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(name, value)


_load_local_mail_settings()


def _csv(value: str) -> list[str]:
    return [item.strip().lower() for item in value.split(",") if item.strip()]


def _int_env(name: str, default: int, *, minimum: int | None = None) -> int:
    raw_value = os.getenv(name, str(default)).strip()
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if minimum is not None and value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}.")
    return value


class Settings:
    def __init__(self) -> None:
        # SQLite for local runs, PostgreSQL in Azure, e.g.
        # postgresql+psycopg://user:pass@server.postgres.database.azure.com:5432/issuedesk?sslmode=require
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./issuedesk.db")

        # "password" : application-managed email/password sessions.
        # "dev"      : the browser picks a demo user. Local use only.
        # "easyauth" : Azure App Service Authentication signs people in with
        #              Google and passes their identity in request headers.
        self.auth_mode = os.getenv("AUTH_MODE", "password").strip().lower()
        if self.auth_mode not in {"dev", "easyauth", "password"}:
            raise RuntimeError("AUTH_MODE must be 'password', 'dev' or 'easyauth'.")
        if self.auth_mode == "easyauth" and self.database_url.lower().startswith("sqlite:"):
            raise RuntimeError("AUTH_MODE=easyauth requires a shared PostgreSQL DATABASE_URL.")
        self.identity_recovery_url = os.getenv(
            "IDENTITY_RECOVERY_URL", "https://accounts.google.com/signin/recovery"
        ).strip()
        if not self.identity_recovery_url.lower().startswith("https://"):
            raise RuntimeError("IDENTITY_RECOVERY_URL must use HTTPS.")
        self.capr_mode = os.getenv("CAPR_MODE", "active").strip().lower()
        if self.capr_mode not in {"observe", "active"}:
            raise RuntimeError("CAPR_MODE must be 'observe' or 'active'.")
        self.run_background_workers = os.getenv("RUN_BACKGROUND_WORKERS", "1") == "1"
        self.sla_targets_approved = os.getenv("SLA_TARGETS_APPROVED", "0") == "1"
        self.auto_close_enabled = os.getenv("AUTO_CLOSE_ENABLED", "0") == "1"
        self.db_pool_size = _int_env("DB_POOL_SIZE", 5, minimum=1)
        self.db_max_overflow = _int_env("DB_MAX_OVERFLOW", 2, minimum=0)

        # Only addresses ending in this domain may use the app (blank = any).
        self.allowed_email_domain = os.getenv("ALLOWED_EMAIL_DOMAIN", "").strip().lower().lstrip("@")

        # These addresses are always admins and receive new-issue alerts.
        self.admin_emails = _csv(os.getenv("ADMIN_EMAILS", ""))
        # Additional recipients for new-issue alerts; this does not grant admin access.
        self.issue_notification_emails = _csv(
            os.getenv("ISSUE_NOTIFICATION_EMAILS", "")
        )

        # Email alerts go out through a Google Workspace mailbox over SMTP.
        # Use a dedicated mailbox such as issuedesk@yourorg.org with an app password.
        # Leave SMTP_USER or SMTP_PASSWORD blank to disable outbound email,
        # including password-reset delivery.
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = _int_env("SMTP_PORT", 587, minimum=1)
        self.smtp_user = os.getenv("SMTP_USER", "")
        self.smtp_password = os.getenv("SMTP_PASSWORD", "")
        self.mail_sender = os.getenv("MAIL_SENDER", "") or self.smtp_user

        # Optional: a Google Chat space incoming-webhook URL. New issues are
        # also posted there so the whole admin team sees them.
        self.google_chat_webhook = os.getenv("GOOGLE_CHAT_WEBHOOK_URL", "")

        self.google_sheets_spreadsheet_id = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
        self.google_sheets_apps_script_url = os.getenv("GOOGLE_SHEETS_APPS_SCRIPT_URL", "").strip()
        self.google_sheets_apps_script_token = os.getenv("GOOGLE_SHEETS_APPS_SCRIPT_TOKEN", "").strip()
        self.google_sheets_service_account_file = os.getenv("GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE", "").strip()
        self.google_sheets_service_account_json = os.getenv("GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", "").strip()
        self.google_sheets_sync_interval = _int_env("GOOGLE_SHEETS_SYNC_INTERVAL", 5, minimum=1)
        self.google_sheets_max_attempts = _int_env("GOOGLE_SHEETS_MAX_ATTEMPTS", 6, minimum=1)

        # Optional OpenAI-compatible chat-completions endpoint. It stays off
        # until a URL, model and API key are all configured.
        self.ai_api_url = os.getenv("AI_API_URL", "").strip()
        self.ai_model = os.getenv("AI_MODEL", "").strip()
        self.ai_api_key = os.getenv("AI_API_KEY", "").strip()
        if self.ai_api_url and not (
            self.ai_api_url.lower().startswith("https://")
            or self.ai_api_url.lower().startswith("http://localhost")
            or self.ai_api_url.lower().startswith("http://127.0.0.1")
        ):
            raise RuntimeError("AI_API_URL must use HTTPS, except for a local development endpoint.")
        self.ai_enabled = bool(self.ai_api_url and self.ai_model and self.ai_api_key)

        # Public address of the app, used for links inside alerts.
        default_app_url = "http://127.0.0.1:8000" if self.auth_mode == "password" else ""
        self.app_url = os.getenv("APP_URL", default_app_url).rstrip("/")
        if self.auth_mode == "password" and self.app_url and not (
            self.app_url.lower().startswith("https://")
            or self.app_url.lower().startswith("http://localhost")
            or self.app_url.lower().startswith("http://127.0.0.1")
        ):
            raise RuntimeError("APP_URL must use HTTPS except for local development.")
        self.auth_session_hours = _int_env("AUTH_SESSION_HOURS", 12, minimum=1)

        # Create demo users on first start (local use only).
        self.seed_demo = os.getenv("SEED_DEMO", "0") == "1"
        # Provision deterministic, non-production login credentials only when
        # using an explicit local launcher.
        self.seed_local_test_accounts = os.getenv("SEED_LOCAL_TEST_ACCOUNTS", "0") == "1"


settings = Settings()

STATUSES = ["new", "in_progress", "waiting", "resolved", "closed"]
PRIORITIES = ["low", "normal", "high", "critical"]
CATEGORIES = [
    "Hardware",
    "Software",
    "Network or internet",
    "Account or login",
    "Printer or projector",
    "Facilities",
    "Process or policy",
    "Other",
]
ORGANIZATION_DEPARTMENTS = ["Admin", "Finance", "Procurement", "HR", "Facilities"]
LEGACY_PROGRAMMES = ["C2TC", "C2FC", "C2C", "C2IC"]
SLA_TARGETS_HOURS = {
    "critical": {"response": 1, "resolution": 4},
    "high": {"response": 2, "resolution": 8},
    "normal": {"response": 8, "resolution": 24},
    "low": {"response": 24, "resolution": 72},
}
SHEET_SYNC_RETRY_DELAYS_SECONDS = [30, 120, 300, 900, 1800]
AUTO_CLOSE_AFTER_HOURS = {"critical": 24, "high": 72, "normal": 120, "low": 168}
