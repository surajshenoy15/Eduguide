import getpass
from sqlalchemy import select, text
from app.core.database import SessionLocal
from app.core.models import User
from app.core.security import hash_password, verify_password

with SessionLocal() as db:
    assert db.scalar(text("SELECT current_database()")) == "candidate_admission_test"

    password = getpass.getpass("Enter NEW reviewer password: ")
    confirm = getpass.getpass("Confirm NEW reviewer password: ")

    if password != confirm:
        raise SystemExit("Passwords do not match.")

    if not 12 <= len(password) <= 128:
        raise SystemExit("Password must contain 12-128 characters.")

    user = db.scalar(
        select(User).where(User.email == "reviewer@example.com")
    )

    if not user:
        user = User(email="reviewer@example.com", role="super_admin")
        db.add(user)

    assert user.role == "super_admin"

    user.password_hash = hash_password(password)
    assert verify_password(password, user.password_hash)

    db.commit()

    print("PASSWORD_RESET: SUCCESS")
    print("EMAIL: reviewer@example.com")
