from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.api.routes import router
from backend.api.demo_switch import router as demo_switch_router
from backend.core.config import Settings, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.core.errors import DuplicateCustomerError, ForbiddenError, NotFoundError, ServiceError, ValidationError


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()
    engine = create_db_engine(config)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        create_tables(engine)
        try:
            yield
        finally:
            engine.dispose()

    application = FastAPI(title=config.app_name, lifespan=lifespan)
    application.state.settings = config
    application.state.engine = engine
    application.state.session_factory = make_session_factory(engine)

    @application.exception_handler(ServiceError)
    async def business_error(request: Request, exc: ServiceError):
        codes = {NotFoundError: 404, ForbiddenError: 403, ValidationError: 422, DuplicateCustomerError: 409}
        return JSONResponse(status_code=codes.get(type(exc), 400), content={"detail": str(exc)})

    @application.exception_handler(RequestValidationError)
    async def request_error(request: Request, exc: RequestValidationError):
        if request.url.path.rstrip("/") in {"/api/demo/switch-tokens", "/api/demo/switch-tokens/revoke"}:
            return JSONResponse(status_code=422, content={"detail": "令牌管理请求格式无效"},
                                headers={"Cache-Control": "no-store"})
        return await request_validation_exception_handler(request, exc)

    @application.get("/health", tags=["健康检查"])
    def health():
        return {"status": "ok"}

    application.include_router(router)
    application.include_router(demo_switch_router)
    return application


app = create_app()
