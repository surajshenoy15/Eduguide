import os
from pathlib import Path
os.environ['EDUGUIDE_IGNORE_DOTENV']='1'   # never load real credentials from .env in tests
os.environ['EMAIL_DELIVERY']='simulated'
os.environ['BREVO_API_KEY']=''
os.environ['ENVIRONMENT']='demo'
os.environ['DATABASE_URL']='sqlite:///./data/test_eduguide.db'
os.environ['REDIS_URL']='memory://'
os.environ['CAREER_INLINE_REFRESH']='false'
os.environ['ANTHROPIC_API_KEY']=''
os.environ['OLLAMA_URL']=''
os.environ['SECRET_KEY']='testing_secret_1234567890_1234567890'
os.environ['OTP_PEPPER']='testing_otp_pepper_12345678'
os.environ['ADMIN_EMAIL']='root-test@example.com'
os.environ['ADMIN_PASSWORD']='StrongTestPassword123!'
Path('data').mkdir(exist_ok=True)
Path('data/test_eduguide.db').unlink(missing_ok=True)
import pytest
from fastapi.testclient import TestClient
from app.main import app

@pytest.fixture(scope='session')
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh_cutoff_cache():
    """Tests write cutoff rows directly, so start each one without remembered cutoff data."""
    from app.features.predictions import data_cache
    data_cache.clear()
    yield
