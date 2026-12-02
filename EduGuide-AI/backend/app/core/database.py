from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import get_settings

settings = get_settings()


def _engine_options(url: str) -> dict:
    if url.startswith('sqlite'):
        return {'connect_args': {'check_same_thread': False}}
    parsed = make_url(url)
    connect_args = {}
    host = parsed.host or ''
    # Supabase (and most managed Postgres) requires TLS.
    if 'sslmode' not in parsed.query and host not in ('localhost', '127.0.0.1', 'postgres'):
        connect_args['sslmode'] = 'require'
    # Supabase transaction pooler (port 6543 / pgbouncer) can't use prepared statements.
    if parsed.port == 6543 or 'pooler.supabase.com' in host:
        connect_args['prepare_threshold'] = None
    return {
        'connect_args': connect_args,
        'pool_size': 5,
        'max_overflow': 10,
        'pool_recycle': 300,
        'pool_timeout': 15,
    }


engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True, **_engine_options(settings.sqlalchemy_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
