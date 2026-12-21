from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.api.routes import router
from app.api.inbox import router as inbox_router
from app.core.config import SPEC, uid
from app.contracts import ContractError

app = FastAPI(title=SPEC["info"]["title"])
app.include_router(router)
app.include_router(inbox_router)
app.openapi = lambda: SPEC


@app.exception_handler(ContractError)
async def error(request, exc):
    status = {
        "UNAUTHORIZED": 401,
        "NOT_FOUND": 404,
        "FILE_TOO_LARGE": 413,
        "UNSUPPORTED_TYPE": 415,
        "VALIDATION_ERROR": 422,
        "EMPTY_FILE": 422,
        "NO_EVIDENCE": 422,
        "MODEL_UNAVAILABLE": 503,
        "INDEX_UNAVAILABLE": 503,
        "DELETE_FAILED": 503,
        "INTERNAL_ERROR": 500,
    }.get(exc.code, 409)
    return JSONResponse(
        dict(code=exc.code, message=exc.message, request_id=uid()), status_code=status
    )


@app.exception_handler(RequestValidationError)
async def validation(request, exc):
    return await error(request, ContractError("VALIDATION_ERROR", "请求参数无效"))
