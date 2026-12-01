"""Run after alembic upgrade head to provision the initial admin."""
from app.core.bootstrap import bootstrap
if __name__=='__main__':
    bootstrap()
    print('Admin bootstrap complete')
