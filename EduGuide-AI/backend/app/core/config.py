import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
from sqlalchemy.engine import make_url
from pydantic_settings import BaseSettings, SettingsConfigDict

# The project's .env lives at the repository root (next to docker-compose.yml); a backend/.env,
# when present, wins. Tests set EDUGUIDE_IGNORE_DOTENV=1 so they never pick up real credentials.
_BACKEND = Path(__file__).resolve().parents[2]
ENV_FILES = () if os.environ.get('EDUGUIDE_IGNORE_DOTENV') == '1' else (
    str(_BACKEND.parent / '.env'), str(_BACKEND / '.env'))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES or None, env_file_encoding='utf-8', extra='ignore')
    environment: str = 'demo'  # demo | production
    app_name: str = 'EduGuide AI'

    admission_mode: str = 'legacy'
    career_intelligence_mode: str = 'legacy'
    ai_mode: str = 'local'
    payment_mode: str = 'legacy'
    email_mode: str = 'legacy'
    allow_synthetic_data: bool = False
    database_url: str = 'sqlite:///./data/eduguide.db'
    redis_url: str = 'redis://localhost:6379/0'
    secret_key: str = 'CHANGE_ME_BEFORE_PRODUCTION_32_RANDOM_CHARACTERS'
    frontend_url: str = 'http://localhost:5173'
    cookie_secure: bool = False
    otp_pepper: str = 'CHANGE_ME_OTP_PEPPER_BEFORE_PRODUCTION'
    demo_otp_code: str = '123456'
    admin_email: str = 'admin@eduguide.example.com'
    admin_password: str = 'ChangeMe123!'
    brevo_api_key: str = ''
    email_delivery: str = 'auto'  # auto | brevo | simulated
    activity_log_retention_days: int = 90
    brevo_sender_email: str = 'support@example.com'
    brevo_sender_name: str = 'EduGuide AI'
    cashfree_client_id: str = ''
    cashfree_client_secret: str = ''
    cashfree_environment: str = 'sandbox'
    cashfree_api_version: str = '2025-01-01'
    public_api_url: str = 'http://localhost:8000'
    r2_endpoint: str = ''
    r2_access_key_id: str = ''
    r2_secret_access_key: str = ''
    r2_bucket: str = ''
    prediction_price_paise: int = 4900
    ollama_url: str = ''
    qwen_model: str = 'qwen3.5:4b'
    anthropic_api_key: str = ''
    assistant_model: str = 'claude-opus-5-5'
    assistant_qwen_model: str = ''  # defaults to qwen_model when empty
    assistant_provider: str = 'auto'  # auto | claude | qwen | offline
    assistant_first_token_seconds: float = 4.0
    assistant_qwen_college_answers: bool = False
    adzuna_app_id: str = ''
    adzuna_app_key: str = ''
    career_inline_refresh: bool = True
    career_refresh_hours: int = 6

    @property
    def demo(self):
        return self.environment == 'demo'

    @property
    def real_staging(self):
        return (
            self.environment == 'staging'
            and self.admission_mode == 'real'
            and self.career_intelligence_mode == 'live'
            and self.ai_mode == 'local'
            and self.payment_mode == 'simulation'
            and self.email_mode == 'simulation'
            and not self.allow_synthetic_data
        )

    @property
    def sqlalchemy_url(self):
        """DATABASE_URL with the psycopg 3 driver (Supabase gives postgres://...)."""
        url = self.database_url
        for prefix in ('postgres://', 'postgresql://'):
            if url.startswith(prefix):
                return 'postgresql+psycopg://' + url[len(prefix):]
        return url

    @property
    def career_live(self):
        """Public, source-linked career feeds are served in every runtime."""
        return self.career_intelligence_mode != 'off'

    @property
    def candidate_runtime(self):
        return self.demo or self.real_staging

    @property
    def payment_simulated(self):
        return self.demo or self.real_staging

    @property
    def email_simulated(self):
        """True when emails are only logged, not sent.

        EMAIL_DELIVERY=auto (default): production always sends; demo sends through
        Brevo once BREVO_API_KEY is set; isolated staging never sends.
        EMAIL_DELIVERY=brevo / simulated forces either behaviour.
        """
        mode = (self.email_delivery or 'auto').lower()
        if mode == 'simulated':
            return True
        if mode == 'brevo':
            return False
        if self.real_staging:
            return True
        return self.demo and not self.brevo_api_key

    def validate_for_runtime(self):

        if self.environment == 'staging':

            if not self.real_staging:
                raise ValueError(
                    'Invalid real staging runtime configuration'
                )

            db = make_url(self.database_url)

            if (
                db.host != 'eduguide-candidate-db'
                or db.database != 'candidate_admission_test'
                or db.username != 'candidate_test'
            ):
                raise ValueError(
                    'Staging must use the isolated admission database'
                )

            for url in (
                self.frontend_url,
                self.public_api_url
            ):
                parsed = urlparse(url)

                if (
                    parsed.hostname != '127.0.0.1'
                    or parsed.scheme != 'http'
                ):
                    raise ValueError(
                        'Simulated integrations require local preview URLs'
                    )

            if any((
                self.cashfree_client_id,
                self.cashfree_client_secret,
                self.brevo_api_key,
                self.r2_bucket,
                self.r2_access_key_id,
                self.r2_secret_access_key
            )):
                raise ValueError(
                    'External service credentials forbidden in staging'
                )

            if (
                len(self.secret_key) < 32
                or self.secret_key.startswith('CHANGE_ME')
                or len(self.otp_pepper) < 32
                or self.otp_pepper.startswith('CHANGE_ME')
            ):
                raise ValueError('Strong local secrets required')

            return

        if self.environment == 'production':

            if (
                self.payment_mode == 'simulation'
                or self.email_mode == 'simulation'
                or self.allow_synthetic_data
            ):
                raise ValueError(
                    'Simulation and synthetic data forbidden in production'
                )

        if self.environment not in ('demo', 'production'):
            raise ValueError('ENVIRONMENT must be demo or production')
        if not self.demo:
            if self.secret_key.startswith('CHANGE_ME') or len(self.secret_key) < 32:
                raise ValueError('Set a strong SECRET_KEY for production')
            if self.otp_pepper.startswith('CHANGE_ME'):
                raise ValueError('Set OTP_PEPPER for production')
            if not self.cookie_secure:
                raise ValueError('COOKIE_SECURE must be true in production')
            if not self.brevo_api_key:
                raise ValueError('BREVO_API_KEY is required in production')
            if not (self.cashfree_client_id and self.cashfree_client_secret):
                raise ValueError('Cashfree credentials are required in production')
            if self.admin_password == 'ChangeMe123!':
                raise ValueError('Change ADMIN_PASSWORD in production')
            if self.frontend_url.startswith('http:') or self.public_api_url.startswith('http:'):
                raise ValueError('HTTPS is required in production')
            if self.database_url.startswith('sqlite'):
                raise ValueError('Use PostgreSQL in production')


@lru_cache
def get_settings():
    return Settings()
