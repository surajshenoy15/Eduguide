from celery import Celery
from app.core.config import get_settings
settings=get_settings()
celery=Celery('eduguide',broker=settings.redis_url,backend=settings.redis_url)
celery.conf.update(task_serializer='json',result_serializer='json',accept_content=['json'],timezone='Asia/Kolkata',enable_utc=True,
                   beat_schedule={'research-scan-daily':{'task':'app.workers.career_tasks.collect_daily','schedule':86400.0}})
celery.autodiscover_tasks(['app.workers'])
