from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError

from app.contracts import ContractError
from app.core.config import SPEC, uid
from app.core.settings import Settings


def create_app(
    mode: str | None = None,
    settings: Settings | None = None,
    *,
    rag_factory=None,
) -> FastAPI:
    """Build an isolated application; tests can choose a temporary database."""
    if settings is None:
        if mode is not None:
            environ = dict(os.environ)
            environ["APP_MODE"] = mode
            settings = Settings.from_env(environ)
        else:
            settings = Settings.from_env()
    if mode is not None and settings.mode != mode:
        raise RuntimeError("mode 与 settings.mode 不一致")

    database = None
    runtime = None
    persistent_router = None
    if settings.mode != "mock":
        from app.api.persistent import create_router
        from app.db.database import Database
        from app.rag.qa import RagService

        if settings.rag_mode == "real" and rag_factory is None:
            from app.rag.real import RagRuntime

            runtime = RagRuntime()
            rag_factory = runtime
        database = Database(settings)
        persistent_router = create_router(
            database,
            settings,
            busy=set(),
            rag_factory=rag_factory or RagService,
        )

    @asynccontextmanager
    async def lifespan(_application):
        try:
            if runtime is not None:
                import asyncio

                await asyncio.to_thread(runtime.start)
            yield
        finally:
            if database is not None:
                database.dispose()
            if runtime is not None:
                await runtime.close()

    application = FastAPI(title=SPEC["info"]["title"], lifespan=lifespan)
    application.state.settings = settings
    application.state.database = database
    if settings.mode == "mock":
        from app.api.inbox import router as inbox_router
        from app.api.routes import router

        application.include_router(router)
        application.include_router(inbox_router)
    else:
        application.include_router(persistent_router)

    @application.get("/healthz", include_in_schema=False)
    def health():
        if database is not None:
            with database.read() as connection:
                connection.exec_driver_sql("SELECT 1 FROM reminders LIMIT 1").close()
            if settings.mode == "mysql" and not (
                settings.storage_dir.is_dir() and os.access(settings.storage_dir, os.W_OK | os.X_OK)
            ):
                return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok", "database": settings.mode, "rag": settings.rag_mode}

    application.openapi = lambda: SPEC

    @application.exception_handler(ContractError)
    async def error(request, exc):
        status = {
            "UNAUTHORIZED": 401,
            "CLOUD_CONSENT_REQUIRED": 403,
            "NOT_FOUND": 404,
            "FILE_TOO_LARGE": 413,
            "UNSUPPORTED_TYPE": 415,
            "VALIDATION_ERROR": 422,
            "EMPTY_FILE": 422,
            "NO_EVIDENCE": 422,
            "MODEL_UNAVAILABLE": 503,
            "INDEX_UNAVAILABLE": 503,
            "DELETE_FAILED": 503,
            "DATABASE_UNAVAILABLE": 503,
            "INTERNAL_ERROR": 500,
        }.get(exc.code, 409)
        return JSONResponse(
            dict(code=exc.code, message=exc.message, request_id=uid()),
            status_code=status,
        )

    @application.exception_handler(RequestValidationError)
    async def validation(request, exc):
        return await error(request, ContractError("VALIDATION_ERROR", "请求参数无效"))

    @application.exception_handler(OperationalError)
    @application.exception_handler(InterfaceError)
    async def database_unavailable(request, exc):
        return await error(
            request,
            ContractError("DATABASE_UNAVAILABLE", "数据服务暂时不可用，请稍后重试"),
        )

    @application.exception_handler(Exception)
    async def unexpected(request, exc):
        return await error(request, ContractError("INTERNAL_ERROR", "服务内部错误"))

    return application


app = create_app()
