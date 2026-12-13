from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from webapi.security import security, allowed_origins, session_router, SecurityConfigurationError


def create_app(read_only: bool | None = None) -> FastAPI:
    # Validate BEFORE importing project settings or mounting operational routes.
    security()
    origins = allowed_origins()
    if read_only is None:
        read_only = os.getenv('API_DASHBOARD_READONLY','0') == '1'
    production = os.getenv('APP_ENV','production').lower() == 'production'
    mocks = os.getenv('API_ENABLE_MOCK_ROUTES','0') == '1'
    if mocks and production:
        raise SecurityConfigurationError('Mock routes are forbidden in production')
    hosts = [v.strip() for v in os.getenv('API_ALLOWED_HOSTS','localhost,127.0.0.1,::1').split(',') if v.strip()]
    if not hosts or any('*' in h or '/' in h for h in hosts):
        raise SecurityConfigurationError('Explicit allowed hosts required')
    app = FastAPI(title='CryptoTrade API', version='1.1.0', docs_url=None if production else '/docs', redoc_url=None)
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Pydantic errors can contain the submitted password in their "input".
        return JSONResponse({'detail':'Invalid request'}, status_code=422)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.add_middleware(CORSMiddleware, allow_origins=list(origins), allow_credentials=False,
                       allow_methods=['GET','POST','PUT'], allow_headers=['Authorization','Content-Type'])

    @app.middleware('http')
    async def boundary(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin not in origins:
            return JSONResponse({'detail':'Origin not allowed'}, status_code=403)
        try:
            response = await call_next(request)
        except (SecurityConfigurationError, sqlite3.Error):
            return JSONResponse({'detail':'Security service unavailable'}, status_code=503)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-CryptoTrade-Data-Source'] = 'SIMULATED' if request.url.path.startswith('/api/v1/mock/') else 'OPERATIONAL'
        return response

    app.include_router(session_router, prefix='/api/v1')
    if read_only:
        from webapi.live_routes import router
        app.include_router(router, prefix='/api/v1')
        @app.get('/health')
        def health():
            return {'status':'ok','financial_data_read_only':True,'process_control':os.getenv('API_ENABLE_PROCESS_CONTROL','0')=='1','mode':'LIVE','timestamp':datetime.now(timezone.utc).isoformat()}
    else:
        from config.settings import settings
        from database.bootstrap import bootstrap_database
        from webapi.routers import router
        from webapi.schemas import HealthResponse
        @app.on_event('startup')
        def startup():
            bootstrap_database(settings.database.url)
        @app.get('/health', response_model=HealthResponse)
        def health():
            return HealthResponse(status='ok',timestamp=datetime.now(timezone.utc),database_url='configured')
        app.include_router(router, prefix='/api/v1')
        if mocks:
            from webapi.mock_api_router import router as mock_router
            app.include_router(mock_router, prefix='/api/v1/mock')
    return app

app = create_app()
