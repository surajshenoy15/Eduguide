import os
from pathlib import Path
os.environ['ENVIRONMENT']='demo'
os.environ['DATABASE_URL']='sqlite:///./data/test_eduguide.db'
os.environ['REDIS_URL']='memory://'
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
