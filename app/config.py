"""Runtime settings, read from environment variables once at import time."""
import os
from pathlib import Path
from urllib.parse import urlsplit


def _load_local_settings() -> None:
    """Read explicitly allowed local settings from .env without another dependency."""
    allowed = {
        "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_STARTTLS", "MAIL_SENDER", "APP_URL",
        "SEED_LOCAL_TEST_ACCOUNTS",
        "LOCAL_TEST_ADMIN_EMAIL", "LOCAL_TEST_ADMIN_PASSWORD",
        "LOCAL_TEST_ADMIN_2_EMAIL", "LOCAL_TEST_ADMIN_2_PASSWORD",
        "LOCAL_TEST_ADMIN_3_EMAIL", "LOCAL_TEST_ADMIN_3_PASSWORD",
        "LOCAL_TEST_ADMIN_4_EMAIL", "LOCAL_TEST_ADMIN_4_PASSWORD",
        "LOCAL_TEST_EMPLOYEE_EMAIL", "LOCAL_TEST_EMPLOYEE_PASSWORD",
        "LOCAL_TEST_EMPLOYEE_2_EMAIL", "LOCAL_TEST_EMPLOYEE_2_PASSWORD",
        "LOCAL_TEST_EMPLOYEE_3_EMAIL", "LOCAL_TEST_EMPLOYEE_3_PASSWORD",
        "LOCAL_TEST_EMPLOYEE_4_EMAIL", "LOCAL_TEST_EMPLOYEE_4_PASSWORD",
        "LOCAL_TEST_EMPLOYEE_5_EMAIL", "LOCAL_TEST_EMPLOYEE_5_PASSWORD",
        "LOCAL_TEST_TICKET_ADMIN_EMAIL", "LOCAL_TEST_TICKET_ADMIN_PASSWORD",
        "LOCAL_TEST_TICKET_ADMIN_2_EMAIL", "LOCAL_TEST_TICKET_ADMIN_2_PASSWORD",
        "LOCAL_TEST_TICKET_ADMIN_3_EMAIL", "LOCAL_TEST_TICKET_ADMIN_3_PASSWORD",
        "LOCAL_TEST_TICKET_ADMIN_4_EMAIL", "LOCAL_TEST_TICKET_ADMIN_4_PASSWORD",
        "LOCAL_TEST_TICKET_ADMIN_5_EMAIL", "LOCAL_TEST_TICKET_ADMIN_5_PASSWORD",
        "LOCAL_TEST_MANAGER_EMAIL", "LOCAL_TEST_MANAGER_PASSWORD",
        "LOCAL_TEST_HEAD_ADMIN_EMAIL", "LOCAL_TEST_HEAD_ADMIN_PASSWORD",
        "LOCAL_TEST_HEAD_PROCUREMENT_EMAIL", "LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD",
        "LOCAL_TEST_HEAD_HR_EMAIL", "LOCAL_TEST_HEAD_HR_PASSWORD",
        "LOCAL_TEST_HEAD_FACILITIES_EMAIL", "LOCAL_TEST_HEAD_FACILITIES_PASSWORD",
        "LOCAL_TEST_DIRECTOR_EMAIL", "LOCAL_TEST_DIRECTOR_PASSWORD",
        "LOCAL_TEST_DIRECTOR_2_EMAIL", "LOCAL_TEST_DIRECTOR_2_PASSWORD",
        "LOCAL_TEST_DIRECTOR_3_EMAIL", "LOCAL_TEST_DIRECTOR_3_PASSWORD",
        "PASSWORD_HASH_CONCURRENCY",
    }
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


_load_local_settings()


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


def _is_valid_endpoint_url(value: str, *, allow_local_http: bool = False) -> bool:
    if not value or value != value.strip() or any(character.isspace() for character in value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    if port is not None and not 0 <= port <= 65535:
        return False
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return False
    if parsed.scheme.lower() == "https":
        return True
    return (
        allow_local_http
        and parsed.scheme.lower() == "http"
        and parsed.hostname.lower() in {"localhost", "127.0.0.1"}
    )


class Settings:
    def __init__(self) -> None:
        on_vercel = bool(os.getenv("VERCEL") or os.getenv("VERCEL_URL"))
        self.app_env = os.getenv("APP_ENV", "development").strip().lower()
        # SQLite for local runs, PostgreSQL in Azure, e.g.
        # postgresql+psycopg://user:pass@server.postgres.database.azure.com:5432/issuedesk?sslmode=require
        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./issuedesk.db")
        if on_vercel and self.database_url.lower().startswith("sqlite:"):
            raise RuntimeError(
                "Vercel deployments require a shared PostgreSQL DATABASE_URL. "
                "Configure DATABASE_URL in the Vercel project environment settings."
            )

        # "password" : application-managed email/password sessions.
        # "dev"      : the browser picks a demo user. Local use only.
        # "easyauth" : Azure App Service Authentication signs people in with
        #              Google and passes their identity in request headers.
        self.auth_mode = os.getenv("AUTH_MODE", "password").strip().lower()
        if self.auth_mode not in {"dev", "easyauth", "password"}:
            raise RuntimeError("AUTH_MODE must be 'password', 'dev' or 'easyauth'.")
        if self.auth_mode == "dev" and (
            on_vercel
            or os.getenv("WEBSITE_SITE_NAME")
            or self.app_env in {"production", "prod", "staging"}
        ):
            raise RuntimeError("AUTH_MODE=dev is only allowed in a local development environment.")
        if self.auth_mode == "easyauth" and self.database_url.lower().startswith("sqlite:"):
            raise RuntimeError("AUTH_MODE=easyauth requires a shared PostgreSQL DATABASE_URL.")
        self.identity_recovery_url = os.getenv(
            "IDENTITY_RECOVERY_URL", "https://accounts.google.com/signin/recovery"
        ).strip()
        if not self.identity_recovery_url.lower().startswith("https://"):
            raise RuntimeError("IDENTITY_RECOVERY_URL must use HTTPS.")
        self.capr_mode = os.getenv("CAPR_MODE", "sequential").strip().lower()
        if self.capr_mode not in {"sequential", "observe", "active"}:
            raise RuntimeError("CAPR_MODE must be 'sequential', 'observe' or 'active'.")
        default_workers = "0" if on_vercel else "1"
        self.run_background_workers = os.getenv("RUN_BACKGROUND_WORKERS", default_workers) == "1"
        self.sla_targets_approved = os.getenv("SLA_TARGETS_APPROVED", "0") == "1"
        self.auto_close_enabled = os.getenv("AUTO_CLOSE_ENABLED", "0") == "1"
        self.db_pool_size = _int_env("DB_POOL_SIZE", 5, minimum=1)
        self.db_max_overflow = _int_env("DB_MAX_OVERFLOW", 2, minimum=0)
        self.password_hash_concurrency = _int_env("PASSWORD_HASH_CONCURRENCY", 2, minimum=1)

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
        # Local unauthenticated SMTP is allowed only for loopback hosts. Remote
        # mail providers require both credentials and should use STARTTLS.
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = _int_env("SMTP_PORT", 587, minimum=1)
        self.smtp_user = os.getenv("SMTP_USER", "")
        self.smtp_password = os.getenv("SMTP_PASSWORD", "")
        self.smtp_starttls = os.getenv("SMTP_STARTTLS", "1").strip().lower() not in {"0", "false", "no", "off"}
        self.smtp_local_no_auth = (
            self.smtp_host.strip().lower() in {"localhost", "127.0.0.1", "::1"}
            and self.smtp_port == 1025
        )
        self.mail_sender = os.getenv("MAIL_SENDER", "") or self.smtp_user or ("issuedesk@localhost" if self.smtp_local_no_auth else "")
        self.smtp_configured = bool(
            self.mail_sender
            and ((self.smtp_user and self.smtp_password) or (self.smtp_local_no_auth and not self.smtp_user and not self.smtp_password))
        )

        # Optional: a Google Chat space incoming-webhook URL. New issues are
        # also posted there so the whole admin team sees them.
        self.google_chat_webhook = os.getenv("GOOGLE_CHAT_WEBHOOK_URL", "").strip()
        if self.google_chat_webhook and not _is_valid_endpoint_url(self.google_chat_webhook):
            raise RuntimeError("GOOGLE_CHAT_WEBHOOK_URL must use HTTPS.")

        # Optional OpenAI-compatible chat-completions endpoint. It stays off
        # until a URL, model and API key are all configured.
        self.ai_api_url = os.getenv("AI_API_URL", "").strip()
        self.ai_model = os.getenv("AI_MODEL", "").strip()
        self.ai_api_key = os.getenv("AI_API_KEY", "").strip()
        if self.ai_api_url and not _is_valid_endpoint_url(self.ai_api_url, allow_local_http=True):
            raise RuntimeError("AI_API_URL must use HTTPS, except for a local development endpoint.")
        self.ai_enabled = bool(self.ai_api_url and self.ai_model and self.ai_api_key)

        # Public address of the app, used for links inside alerts.
        if os.getenv("VERCEL_URL"):
            default_app_url = f"https://{os.environ['VERCEL_URL']}"
        else:
            default_app_url = "http://127.0.0.1:8000" if self.auth_mode == "password" else ""
        self.app_url = os.getenv("APP_URL", default_app_url).rstrip("/")
        if self.auth_mode == "password" and self.app_url and not _is_valid_endpoint_url(self.app_url, allow_local_http=True):
            raise RuntimeError("APP_URL must use HTTPS except for local development.")
        if (
            self.app_env in {"production", "prod", "staging"}
            and self.auth_mode == "password"
            and not self.app_url.lower().startswith("https://")
        ):
            raise RuntimeError("APP_URL must use HTTPS when password authentication is deployed.")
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
AUTO_CLOSE_AFTER_HOURS = {"critical": 24, "high": 72, "normal": 120, "low": 168}
