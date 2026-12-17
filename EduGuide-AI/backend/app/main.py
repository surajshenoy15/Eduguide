from contextlib import asynccontextmanager
from urllib.parse import urlparse
from fastapi import Depends, FastAPI, Request, HTTPException
from sqlalchemy.orm import Session
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import get_settings
from app.core.bootstrap import bootstrap
from app.core.database import get_db
from app.core.pricing import price_inr
from app.features.auth.routes import router as auth_router
from app.features.predictions.routes import router as prediction_router
from app.features.payments.routes import router as payment_router
from app.features.admin.routes import router as admin_router
from app.features.career.routes import router as career_router
from app.features.reports.routes import router as reports_router
from app.features.admissions.routes import router as verified_data_router
from app.features.legal.routes import router as legal_router, admin_router as admin_legal_router
from app.features.guide.routes import router as guide_router
from app.features.chat.routes import router as chat_router
from app.features.assistant.routes import router as assistant_router

settings=get_settings()

@asynccontextmanager
async def lifespan(app:FastAPI):
    settings.validate_for_runtime()
    bootstrap()
    from app.features.career.inline_refresh import start as start_career_refresh
    start_career_refresh()
    import asyncio
    from app.features.assistant.routes import warm_up_qwen
    asyncio.get_running_loop().create_task(warm_up_qwen())
    # Build the assistant's college index in the background so the first chat is instant.
    from app.features.assistant.college_context import warm_up as warm_up_colleges
    asyncio.get_running_loop().run_in_executor(None, warm_up_colleges)
    if not settings.database_url.startswith('sqlite'):
        from app.features.predictions.routes import warm_up_options
        asyncio.get_running_loop().run_in_executor(None, warm_up_options)
    yield

_docs={} if settings.api_docs else {'docs_url':None,'redoc_url':None,'openapi_url':None}
app=FastAPI(title='Namma College API',lifespan=lifespan,**_docs)
app.add_middleware(CORSMiddleware,allow_origins=[settings.frontend_url],allow_credentials=True,allow_methods=['GET','POST','PUT','OPTIONS'],allow_headers=['Content-Type','Authorization'])

@app.middleware('http')
async def origin_check(request:Request,call_next):
    if request.method in ('POST','PUT','PATCH','DELETE') and request.url.path.startswith('/api/'):
        origin=request.headers.get('origin')
        # Require matching Origin when a browser sends it; non-browser clients must use authentication.
        if origin and origin != settings.frontend_url:
            return JSONResponse({'detail':'Untrusted origin'},status_code=403)
        if settings.environment=='production' and request.url.path!='/api/v1/payments/webhook':
            # Cross-site form posts cannot include application/json. Cookie-based POSTs require JSON or multipart upload.
            content=request.headers.get('content-type','')
            if request.method=='POST' and not (content.startswith('application/json') or content.startswith('multipart/form-data')):
                return JSONResponse({'detail':'Unsupported content type'},status_code=415)
    response=await call_next(request)
    response.headers.setdefault('X-Content-Type-Options','nosniff')
    response.headers.setdefault('Referrer-Policy','no-referrer')
    # Answers can hold personal data, so nothing between us and the browser may keep a copy.
    response.headers.setdefault('Cache-Control','no-store')
    return response

# Outermost: records every API request (and crashes) in the admin activity log.
from app.core.activity import ActivityMiddleware
app.add_middleware(ActivityMiddleware)

@app.get('/health',tags=['System'])
def health():
    return {'status':'ok'}

@app.get('/api/v1/config/public',tags=['System'])
def public_config(db:Session=Depends(get_db)):
    # Only what the site needs to show. How the server is set up stays private.
    return {'price_inr':price_inr(db),'payment_simulated':settings.payment_simulated}

for router in (auth_router,prediction_router,payment_router,admin_router,career_router,reports_router,verified_data_router,legal_router,admin_legal_router,guide_router,chat_router,assistant_router):
    app.include_router(router,prefix='/api/v1')


# EDUGUIDE_HISTORICAL_PREVIEW_V1
from app.features.predictions.historical_preview_api import (
    router as historical_preview_router,
)

app.include_router(historical_preview_router)


# EDUGUIDE_ADMISSION_2026_PREVIEW_V1
from app.features.predictions.admission_2026_preview_api import (
    router as admission_2026_preview_router,
)

app.include_router(admission_2026_preview_router)


# EDUGUIDE_CANDIDATE_ADMISSION_PREVIEW_V1
from app.features.predictions.candidate_preview import (
    router as candidate_preview_router
)

app.include_router(candidate_preview_router, prefix="/api/v1")


# Automatic cutoff PDF ingestion.
from app.features.admissions.pdf_routes import router as pdf_import_router

app.include_router(pdf_import_router, prefix="/api/v1")
