from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.api.routes import router
from backend.core.config import Settings, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.core.errors import ForbiddenError, NotFoundError, ServiceError, ValidationError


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
        codes = {NotFoundError: 404, ForbiddenError: 403, ValidationError: 422}
        return JSONResponse(status_code=codes.get(type(exc), 400), content={"detail": str(exc)})

    @application.get("/health", tags=["健康检查"])
    def health():
        return {"status": "ok"}

    application.include_router(router)
    return application


app = create_app()
